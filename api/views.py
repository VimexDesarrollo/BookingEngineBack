import datetime

from django.db import transaction
from rest_framework import generics
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework import status
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from .models import Booking, Residence
from .pricelabs import get_pricing
from .serializers import BookingCreateSerializer, ResidenceInternalSerializer, ResidencePublicDetailSerializer, ResidencePublicSerializer
from .services import expand_booking_to_dates, generate_unique_slug


def _int_param(value: str, name: str) -> int:
    """Convierte un query param a int. Lanza 400 si el valor no es numérico."""
    try:
        return int(value.replace("+", ""))
    except (ValueError, AttributeError):
        raise ValidationError({name: "Debe ser un número entero válido."})


def _pricing_range_from_query(query_params) -> tuple[datetime.date, datetime.date] | None:
    """
    Read optional checkin/checkout query params.
    Returns None when neither is present, otherwise validates the range.
    """
    checkin_str = query_params.get("checkin")
    checkout_str = query_params.get("checkout")

    if not checkin_str and not checkout_str:
        return None

    if not checkin_str or not checkout_str:
        raise ValidationError({"detail": "checkin y checkout son requeridos juntos (formato YYYY-MM-DD)."})

    try:
        checkin = datetime.date.fromisoformat(checkin_str)
        checkout = datetime.date.fromisoformat(checkout_str)
    except ValueError:
        raise ValidationError({"detail": "Formato de fecha inválido. Usa YYYY-MM-DD."})

    if checkout <= checkin:
        raise ValidationError({"detail": "checkout debe ser posterior a checkin."})

    if (checkout - checkin).days > 90:
        raise ValidationError({"detail": "El rango máximo es 90 noches."})

    return checkin, checkout


# ---------------------------------------------------------------------------
# Paginación: 6 residencias por página en endpoints públicos
# ---------------------------------------------------------------------------
class SixPerPagePagination(PageNumberPagination):
    page_size = 6


# ---------------------------------------------------------------------------
# PUBLIC LIST — GET /api/residences/
# Lista residencias activas con filtros opcionales via query params.
# Sin autenticación. Solo lectura.
#
# Query params soportados:
#   destination   — filtra por destino exacto (ej: "Tulum")
#   category      — filtra por tipo de propiedad (ej: "villa")
#   zone          — filtra por colonia/zona
#   beds          — mínimo de camas (acepta "2" o "2+")
#   guests        — mínimo de huéspedes (acepta "4" o "4+")
#   bedrooms      — mínimo de recámaras
#   priceMin      — precio mínimo por noche en USD
#   priceMax      — precio máximo por noche en USD
#   amenity       — amenidad requerida, repetible (?amenity=pool&amenity=parking)
#   quick         — igual que amenity, alias para filtros rápidos del frontend
#   pets          — "true" agrega "pets-allowed" a los requeridos
#   sort          — orden: price-asc | price-desc | guests-desc | beds-desc
#   checkin       — fecha de entrada (YYYY-MM-DD) opcional para precio dinámico
#   checkout      — fecha de salida (YYYY-MM-DD) opcional para precio dinámico
# ---------------------------------------------------------------------------
class ResidencePublicListView(generics.ListAPIView):
    serializer_class   = ResidencePublicSerializer
    pagination_class   = SixPerPagePagination
    permission_classes = [AllowAny]
    throttle_classes   = [AnonRateThrottle]  # límite configurado en REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['anon']

    def get_queryset(self):
        # Base: solo residencias publicadas, orden por defecto más reciente primero
        qs = Residence.objects.filter(status=Residence.Status.ACTIVE).order_by("-created_at")
        q  = self.request.query_params

        # Filtros de texto / valores exactos
        if q.get("nom"):
            qs = qs.filter(nom=q["nom"])
        if q.get("destination"):
            qs = qs.filter(destination=q["destination"])
        if q.get("category"):
            qs = qs.filter(category=q["category"])
        zone_value = q.get("zone") or q.get("location")
        if zone_value:
            qs = qs.filter(zone=zone_value)

        # Filtros numéricos — _int_param valida y lanza 400 si el valor no es numérico
        if q.get("beds"):
            qs = qs.filter(beds__gte=_int_param(q["beds"], "beds"))
        if q.get("guests"):
            qs = qs.filter(guests__gte=_int_param(q["guests"], "guests"))
        if q.get("bedrooms"):
            qs = qs.filter(bedrooms__gte=_int_param(q["bedrooms"], "bedrooms"))
        if q.get("priceMin"):
            qs = qs.filter(nightly_rate_usd__gte=_int_param(q["priceMin"], "priceMin"))
        if q.get("priceMax"):
            qs = qs.filter(nightly_rate_usd__lte=_int_param(q["priceMax"], "priceMax"))

        # Filtro de amenidades: se construye un set de slugs requeridos
        # combinando ?amenity=, ?quick= y ?pets=true
        # NOTA: este filtro itera en Python porque SQLite no soporta JSON containment.
        # En PostgreSQL se puede reemplazar por amenities__contains=[slug]
        required = q.getlist("amenity") + q.getlist("quick")
        if q.get("pets") == "true":
            required += ["pets-allowed"]
        if required:
            required_set = set(required)
            ids = [r.pk for r in qs if required_set.issubset(set(r.amenities or []))]
            qs = qs.filter(pk__in=ids)

        # Ordenamiento — sin sort el orden lo define el ORM (por defecto: id)
        sort = q.get("sort")
        if sort == "price-asc":
            qs = qs.order_by("nightly_rate_usd")
        elif sort == "price-desc":
            qs = qs.order_by("-nightly_rate_usd")
        elif sort == "guests-desc":
            qs = qs.order_by("-guests")
        elif sort == "beds-desc":
            qs = qs.order_by("-beds")

        return qs

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        pricing_range = _pricing_range_from_query(request.query_params)

        if pricing_range:
            checkin, checkout = pricing_range
            stay_nights = (checkout - checkin).days

            # Respect minimum-stay rules for the selected range.
            queryset = queryset.filter(min_nights__lte=stay_nights)


        page = self.paginate_queryset(queryset)
        residences = list(page if page is not None else queryset)

        if pricing_range:
            checkin, checkout = pricing_range

            # If checkin/checkout are provided, expose a stay-specific
            # nightly display rate (average over the requested range).
            for residence in residences:
                original_base_rate = residence.nightly_rate_usd
                original_promotional_rate = residence.promotional_nightly_rate_usd
                pricing = get_pricing(
                    base_rate=original_base_rate,
                    pricelabs_listing_id=residence.pricelabs_listing_id,
                    checkin=checkin,
                    checkout=checkout,
                )
                nights_count = pricing.get("nights_count") or len(pricing.get("nights", []))
                if nights_count > 0:
                    dynamic_base_rate = round(pricing["subtotal"] / nights_count)
                    residence.nightly_rate_usd = dynamic_base_rate

                    if (
                        original_promotional_rate
                        and original_promotional_rate > 0
                        and original_promotional_rate < original_base_rate
                    ):
                        discount_ratio = original_promotional_rate / original_base_rate
                        dynamic_promotional_rate = max(1, round(dynamic_base_rate * discount_ratio))
                        residence.promotional_nightly_rate_usd = (
                            dynamic_promotional_rate if dynamic_promotional_rate < dynamic_base_rate else None
                        )

        serializer = self.get_serializer(residences, many=True)
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)


# ---------------------------------------------------------------------------
# PUBLIC DETAIL — GET /api/residences/<slug>/
# Devuelve el detalle completo de una residencia activa buscada por slug.
# Sin autenticación. Solo lectura.
# Usa ResidencePublicDetailSerializer que incluye secciones editoriales
# (location_section, reviews_section, room_details_section, map_section).
# ---------------------------------------------------------------------------
class ResidencePublicDetailView(generics.RetrieveAPIView):
    serializer_class   = ResidencePublicDetailSerializer
    permission_classes = [AllowAny]
    throttle_classes   = [AnonRateThrottle]
    queryset           = Residence.objects.filter(status=Residence.Status.ACTIVE)
    lookup_field       = "slug"  # busca por /api/residences/mi-villa-en-tulum/


# ---------------------------------------------------------------------------
# INTERNAL LIST + CREATE — GET|POST /api/internal/residences/
# Acceso exclusivo para personal Vimex (is_staff=True via IsAdminUser).
#
# GET  → lista todas las residencias (cualquier status), ordenadas por más reciente
# POST → crea una nueva residencia
#        - Si no viene slug, se genera automáticamente desde el nombre
#        - El owner se asigna al usuario autenticado que hace el request
# ---------------------------------------------------------------------------
class ResidenceInternalListCreateView(generics.ListCreateAPIView):
    serializer_class   = ResidenceInternalSerializer
    permission_classes = [IsAdminUser]
    queryset           = Residence.objects.all().order_by("-created_at")

    def perform_create(self, serializer):
        # Genera slug único si no viene en el payload
        slug = (
            serializer.validated_data.get("slug")
            or generate_unique_slug(serializer.validated_data["name"])
        )
        owner = self.request.user if self.request.user.is_authenticated else None
        serializer.save(slug=slug, owner=owner)


# ---------------------------------------------------------------------------
# PUBLIC PRICING — GET /api/residences/<slug>/pricing/?checkin=YYYY-MM-DD&checkout=YYYY-MM-DD
# Devuelve el desglose de tarifas noche a noche para un rango de fechas dado.
# En producción llama a PriceLabs cuando PRICELABS_API_KEY está en el entorno
# y la residencia tiene pricelabs_listing_id. En desarrollo usa el mock.
# ---------------------------------------------------------------------------
class ResidencePricingView(APIView):
    permission_classes = [AllowAny]
    throttle_classes   = [AnonRateThrottle]

    def get(self, request, slug):
        try:
            residence = Residence.objects.get(slug=slug, status=Residence.Status.ACTIVE)
        except Residence.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)

        checkin_str  = request.query_params.get("checkin")
        checkout_str = request.query_params.get("checkout")

        if not checkin_str or not checkout_str:
            return Response({"detail": "checkin y checkout son requeridos (formato YYYY-MM-DD)."}, status=400)

        try:
            checkin  = datetime.date.fromisoformat(checkin_str)
            checkout = datetime.date.fromisoformat(checkout_str)
        except ValueError:
            return Response({"detail": "Formato de fecha inválido. Usa YYYY-MM-DD."}, status=400)

        if checkout <= checkin:
            return Response({"detail": "checkout debe ser posterior a checkin."}, status=400)

        if (checkout - checkin).days > 90:
            return Response({"detail": "El rango máximo es 90 noches."}, status=400)

        pricing = get_pricing(
            base_rate=residence.nightly_rate_usd,
            pricelabs_listing_id=residence.pricelabs_listing_id,
            checkin=checkin,
            checkout=checkout,
        )
        return Response(pricing)




_AVAILABILITY_TIMEZONE = "America/Cancun"
_AVAILABILITY_MAX_DAYS = 365


class ResidenceAvailabilityView(APIView):
    """
    GET /api/residences/<uuid>/availability/?start=YYYY-MM-DD&end=YYYY-MM-DD

    Devuelve las fechas bloqueadas derivadas de reservas CONFIRMED o PENDING.
    El día de check_out no se bloquea (el huésped ya salió).
    Rango máximo: 365 días.
    """

    permission_classes = [AllowAny]
    throttle_classes = [AnonRateThrottle]

    def get(self, request, pk):
        try:
            residence = Residence.objects.get(pk=pk, status=Residence.Status.ACTIVE)
        except Residence.DoesNotExist:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)

        start_str = request.query_params.get("start")
        end_str = request.query_params.get("end")

        if not start_str or not end_str:
            return Response(
                {"detail": "Los parámetros start y end son obligatorios (YYYY-MM-DD)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            start = datetime.date.fromisoformat(start_str)
            end = datetime.date.fromisoformat(end_str)
        except ValueError:
            return Response(
                {"detail": "Formato de fecha inválido. Usa YYYY-MM-DD."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if start > end:
            return Response(
                {"detail": "start debe ser anterior o igual a end."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if (end - start).days > _AVAILABILITY_MAX_DAYS:
            return Response(
                {"detail": f"El rango máximo es {_AVAILABILITY_MAX_DAYS} días."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        bookings = residence.bookings.filter(
            status__in=[Booking.Status.CONFIRMED, Booking.Status.PENDING],
            check_in__lt=end,
            check_out__gt=start,
        ).values_list("check_in", "check_out")

        # Expandimos cada reserva a días individuales usando la función pura.
        # Recortamos al rango pedido para no devolver fechas fuera de [start, end].
        blocked: set[datetime.date] = set()
        for check_in, check_out in bookings:
            clipped_in  = max(check_in, start)
            clipped_out = min(check_out, end + datetime.timedelta(days=1))
            blocked.update(expand_booking_to_dates(clipped_in, clipped_out))

        return Response({
            "residence_id": str(residence.pk),
            "start": start_str,
            "end": end_str,
            "blocked_dates": sorted(d.isoformat() for d in blocked),
            "min_nights": residence.min_nights,
            "timezone": _AVAILABILITY_TIMEZONE,
        })


class BookingStatusConflict(APIException):
    status_code = 409
    default_detail = {"code": "BOOKING_STATUS_CONFLICT", "detail": "Transition not allowed."}
    default_code = "BOOKING_STATUS_CONFLICT"


class BookingConfirmView(APIView):
    """POST /api/bookings/<uuid>/confirm/ — solo admin."""

    permission_classes = [IsAdminUser]

    def post(self, request, pk):
        try:
            booking = Booking.objects.get(pk=pk)
        except Booking.DoesNotExist:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)

        if booking.status == Booking.Status.CONFIRMED:
            raise BookingStatusConflict()

        booking.status = Booking.Status.CONFIRMED
        booking.save(update_fields=["status", "updated_at"])
        return Response({"id": str(booking.pk), "status": booking.status})


class BookingCancelView(APIView):
    """POST /api/bookings/<uuid>/cancel/ — solo admin."""

    permission_classes = [IsAdminUser]

    def post(self, request, pk):
        try:
            booking = Booking.objects.get(pk=pk)
        except Booking.DoesNotExist:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)

        if booking.status == Booking.Status.CANCELLED:
            raise BookingStatusConflict()

        booking.status = Booking.Status.CANCELLED
        booking.save(update_fields=["status", "updated_at"])
        return Response({"id": str(booking.pk), "status": booking.status})


class BookingCreateView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [AnonRateThrottle]

    def post(self, request):
        payload = request.data.copy()
        residence_id = payload.get("residence_id")

        if not residence_id:
            return Response({"residence_id": ["This field is required."]}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            residence = Residence.objects.select_for_update().filter(
                pk=residence_id,
                status=Residence.Status.ACTIVE,
            ).first()

            if not residence:
                return Response(
                    {"residence_id": ["Residence not found or inactive."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            serializer = BookingCreateSerializer(data=payload)
            serializer.is_valid(raise_exception=True)
            booking = serializer.save()

        return Response(BookingCreateSerializer(booking).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# INTERNAL DETAIL — GET|PUT|PATCH|DELETE /api/internal/residences/<uuid>/
# Acceso exclusivo para personal Vimex (is_staff=True via IsAdminUser).
#
# GET    → detalle completo de cualquier residencia (sin importar status)
# PUT    → reemplaza todos los campos (update completo)
# PATCH  → actualiza solo los campos enviados (update parcial)
# DELETE → elimina físicamente el registro
#
# NOTA: no hay soft delete implementado. Si se necesita archivar en lugar
# de borrar, usar PATCH con {"status": "archived"}.
# ---------------------------------------------------------------------------
class ResidenceInternalDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class   = ResidenceInternalSerializer
    permission_classes = [IsAdminUser]
    queryset           = Residence.objects.all()  # sin filtro de status, acceso total
