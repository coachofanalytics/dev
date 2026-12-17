from django.urls import path
from . import views

app_name = 'accounts'
urlpatterns = [
    #=============================USERS VIEWS=====================================
    path('', views.home, name='home'),
    path('join/', views.join, name='join'),
    path('login/', views.login_view, name='account-login'),
    path('profile/', views.profile, name='account-profile'),
    
    path(
    "payment-information/",
    views.payment_information_list,
    name="payment_information_list"
),
    path(
    "payment-information/create/",
    views.PaymentInformationCreateView.as_view(),
    name="payment_information_create",
),
]