from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('add-items/<int:order_id>/', views.add_items, name='add-items'),
    path('complete-order/<int:order_id>/', views.complete_order, name='complete-order'),
    path('orders/<int:order_id>/status/', views.update_order_status, name='order-status'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('customers/', views.customers_list, name='customers'),
    path('orders/', views.orders_list, name='orders'),
    path('expenses/', views.expenses, name='expenses'),
    path('reports/', views.report, name='report'),
    path('salary/', views.salary_overview, name='salary'),
    path('salary/clear/', views.clear_attendance, name='clear-attendance'),
    path('orders/<int:order_id>/', views.order_detail, name='order-detail'),
    path('orders/<int:order_id>/delete/', views.delete_order, name='order-delete'),
    path('expenses/<int:expense_id>/delete/', views.delete_expense, name='expense-delete'),
    path('api/orders/', views.order_api, name='order-api'),

]
