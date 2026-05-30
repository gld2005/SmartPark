from django.urls import path

from . import views

app_name = "parking"

urlpatterns = [
    path("", views.home, name="home"),
    path("dashboard/redirect/", views.dashboard_redirect, name="dashboard_redirect"),
    path("register/", views.register_view, name="register"),
    path("login/", views.SmartParkLoginView.as_view(), name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("parking/search/", views.parking_search, name="parking_search"),
    path("parking/lots/<int:pk>/", views.parking_lot_detail, name="parking_lot_detail"),
    path("parking/spaces/<int:pk>/", views.parking_space_detail, name="parking_space_detail"),
    path("reservations/add/", views.reservation_create, name="reservation_create"),
    path("reservations/", views.reservation_list, name="reservation_list"),
    path("reservations/<int:pk>/cancel/", views.reservation_cancel, name="reservation_cancel"),
    path("reservations/<int:pk>/pay/", views.reservation_pay, name="reservation_pay"),
    path("dashboard/", views.driver_dashboard, name="driver_dashboard"),
    path("admin-dashboard/", views.admin_dashboard, name="admin_dashboard"),
    path("admin-dashboard/users/", views.admin_user_list, name="admin_user_list"),
    path("admin-dashboard/lots/", views.admin_lot_list, name="admin_lot_list"),
    path("admin-dashboard/lots/add/", views.admin_lot_create, name="admin_lot_create"),
    path("admin-dashboard/lots/<int:pk>/", views.admin_lot_detail, name="admin_lot_detail"),
    path("admin-dashboard/lots/<int:pk>/edit/", views.admin_lot_update, name="admin_lot_update"),
    path("admin-dashboard/lots/<int:pk>/delete/", views.admin_lot_delete, name="admin_lot_delete"),
    path("admin-dashboard/spaces/", views.admin_space_list, name="admin_space_list"),
    path("admin-dashboard/spaces/add/", views.admin_space_create, name="admin_space_create"),
    path("admin-dashboard/spaces/<int:pk>/edit/", views.admin_space_update, name="admin_space_update"),
    path("admin-dashboard/spaces/<int:pk>/delete/", views.admin_space_delete, name="admin_space_delete"),
    path("vehicles/", views.vehicle_list, name="vehicle_list"),
    path("vehicles/add/", views.vehicle_create, name="vehicle_create"),
    path("vehicles/<int:pk>/edit/", views.vehicle_update, name="vehicle_update"),
    path("vehicles/<int:pk>/delete/", views.vehicle_delete, name="vehicle_delete"),
]
