from django.urls import path

from .views import (
    BookingCancelView,
    BookingConfirmView,
    BookingCreateView,
    ResidenceAvailabilityView,
    ResidenceInternalDetailView,
    ResidenceInternalListCreateView,
    ResidencePublicDetailView,
    ResidencePublicListView,
    ResidencePricingView,
)

urlpatterns = [
    # Public — frontend
    path("bookings/", BookingCreateView.as_view(), name="bookings-create"),
    path("bookings/<uuid:pk>/confirm/", BookingConfirmView.as_view(), name="bookings-confirm"),
    path("bookings/<uuid:pk>/cancel/", BookingCancelView.as_view(), name="bookings-cancel"),
    path("residences/", ResidencePublicListView.as_view(), name="residences-public-list"),
    path("residences/<slug:slug>/", ResidencePublicDetailView.as_view(), name="residences-public-detail"),
    path("residences/<slug:slug>/pricing/", ResidencePricingView.as_view(), name="residences-public-pricing"),
    path("residences/<uuid:pk>/availability/", ResidenceAvailabilityView.as_view(), name="residences-public-availability"),

    # Internal — personal Vimex (requiere is_staff/is_superuser)
    path("internal/residences/", ResidenceInternalListCreateView.as_view(), name="residences-internal-list"),
    path("internal/residences/<uuid:pk>/", ResidenceInternalDetailView.as_view(), name="residences-internal-detail"),
]
