from datetime import timedelta

from django.apps import apps
from django.db import OperationalError
from django.db.models import Count, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import CustomerForm, OrderForm, OrderItemForm, RemainingBalanceUpdateForm, ExpenseForm, WorkerSalaryForm
from .models import Customer, Order, OrderItem, Expense, WorkerSalary

RANGE_OPTIONS = [
    ("daily", "Daily"),
    ("monthly", "Monthly"),
    ("yearly", "Yearly"),
]


def get_cutoff(range_key):
    today = timezone.localdate()
    if range_key == "daily":
        return today
    if range_key == "monthly":
        return today - timedelta(days=30)
    if range_key == "yearly":
        return today - timedelta(days=365)
    return None


def safe_expense_query(cutoff=None):
    try:
        qs = Expense.objects.all()
        if cutoff:
            qs = qs.filter(date__gte=cutoff)
        return qs, False
    except OperationalError:
        return Expense.objects.none(), True


def safe_salary_query(cutoff=None):
    try:
        qs = WorkerSalary.objects.all()
        if cutoff:
            qs = qs.filter(date__gte=cutoff)
        return qs, False
    except OperationalError:
        return WorkerSalary.objects.none(), True


def home(request):
    if request.method == "POST":
        customer_form = CustomerForm(request.POST)
        order_form = OrderForm(request.POST)

        if customer_form.is_valid() and order_form.is_valid():
            customer = customer_form.save()

            order = order_form.save(commit=False)
            order.customer = customer
            order.save()

            return redirect("add-items", order_id=order.id)
    else:
        customer_form = CustomerForm()
        order_form = OrderForm()

    return render(
        request,
        "orders/home.html",
        {
            "customer_form": customer_form,
            "order_form": order_form,
        },
    )


def add_items(request, order_id):
    order = get_object_or_404(Order, id=order_id)
    item_form = OrderItemForm(request.POST or None)

    if request.method == "POST" and item_form.is_valid():
        order_item = item_form.save(commit=False)
        order_item.order = order
        order_item.save()
        order.calculate_amount()
        return redirect("add-items", order_id=order.id)

    return render(
        request,
        "orders/order_form.html",
        {
            "order": order,
            "item_form": item_form,
        },
    )


def complete_order(request, order_id):
    order = get_object_or_404(Order, id=order_id)

    order.advance_paid += order.remaining_balance
    order.remaining_balance = 0
    order.is_completed = True
    order.save()

    return redirect("home")


@require_POST
def update_order_status(request, order_id):
    order = get_object_or_404(Order, id=order_id)
    status = request.POST.get("status")

    if status == "completed":
        order.is_completed = True
    elif status == "pending":
        order.is_completed = False

    order.save(update_fields=["is_completed"])
    return redirect("orders")


def dashboard(request):
    try:
        customers_count = Customer.objects.count()
        orders_count = Order.objects.count()
        income = Order.objects.aggregate(total=Sum("advance_paid"))["total"] or 0
    except OperationalError:
        customers_count = 0
        orders_count = 0
        income = 0

    # Optional dependency: keep salary as 0 if expenses app/model is not installed.
    try:
        salary_model = apps.get_model("expenses", "Salary", require_ready=False)
    except LookupError:
        salary_model = None

    if salary_model is None:
        salary = 0
    else:
        try:
            salary = salary_model.objects.aggregate(total=Sum("amount"))["total"] or 0
        except OperationalError:
            salary = 0

    context = {
        "customers_count": customers_count,
        "orders_count": orders_count,
        "income": income,
        "salary": salary,
    }

    return render(request, "orders/dashboard.html", context)


def expenses(request):
    filter_range = request.GET.get("range", "monthly")
    cutoff = get_cutoff(filter_range)

    form = ExpenseForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("expenses")

    expenses_qs, missing = safe_expense_query(cutoff)
    total = 0 if missing else expenses_qs.aggregate(total=Sum("amount"))["total"] or 0

    return render(
        request,
        "orders/expenses.html",
        {
            "expenses": expenses_qs,
            "form": form,
            "total": total,
            "filter_range": filter_range,
            "filter_range_label": dict(RANGE_OPTIONS).get(filter_range, "All Time"),
            "range_options": RANGE_OPTIONS,
            "expenses_missing": missing,
        },
    )


def delete_expense(request, expense_id):
    expense = get_object_or_404(Expense, id=expense_id)
    if request.method == "POST":
        expense.delete()
        return redirect("expenses")
    return render(request, "orders/expense_confirm_delete.html", {"expense": expense})


def salary_overview(request):
    filter_range = request.GET.get("range", "monthly")
    cutoff = get_cutoff(filter_range)

    form = WorkerSalaryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("salary")

    salaries_qs, missing = safe_salary_query(cutoff)
    attendance_counts = {key: 0 for key, _ in WorkerSalary.STATUS_CHOICES}
    if not missing:
        for record in salaries_qs.values("status").annotate(count=Count("id")):
            attendance_counts[record["status"]] = record["count"]
    attendance_summary = [
        (status, label, attendance_counts.get(status, 0))
        for status, label in WorkerSalary.STATUS_CHOICES
    ]

    return render(
        request,
        "orders/salary.html",
        {
            "form": form,
            "salaries": salaries_qs,
            "filter_range": filter_range,
            "filter_range_label": dict(RANGE_OPTIONS).get(filter_range, "All Time"),
            "range_options": RANGE_OPTIONS,
            "salary_missing": missing,
            "attendance_summary": attendance_summary,
        },
    )


def clear_attendance(request):
    if request.method == "POST":
        WorkerSalary.objects.all().delete()
    return redirect("salary")

def customers_list(request):
    filter_range = request.GET.get("range", "monthly")
    cutoff = get_cutoff(filter_range)

    customers_qs = Customer.objects.all()
    if cutoff:
        customers_qs = customers_qs.filter(order__order_date__gte=cutoff)
    customers_qs = customers_qs.distinct()

    order_filter = {}
    if cutoff:
        order_filter["order_date__gte"] = cutoff
    orders_in_range = Order.objects.filter(**order_filter)

    customer_data = []
    for customer in customers_qs:
        last_order = orders_in_range.filter(customer=customer).order_by('-order_date').first()
        customer_data.append({
            'name': customer.name,
            'phone': customer.mobile,
            'address': customer.address,
            'order_date': last_order.order_date if last_order else '-',
            'advance': last_order.advance_paid if last_order else 0,
        })

    return render(request, 'orders/customer.html', {
        'customers': customer_data,
        'filter_range': filter_range,
        'filter_range_label': dict(RANGE_OPTIONS).get(filter_range, 'All Time'),
        'range_options': RANGE_OPTIONS,
    })

def report(request):
    filter_range = request.GET.get("range", "monthly")
    cutoff = get_cutoff(filter_range)

    orders_qs = Order.objects.select_related("customer")
    if cutoff:
        orders_qs = orders_qs.filter(order_date__gte=cutoff)

    revenue_total = orders_qs.aggregate(total=Sum("total_amount"))["total"] or 0
    expenses_qs, expenses_missing = safe_expense_query(cutoff)
    expenses_total = 0 if expenses_missing else expenses_qs.aggregate(total=Sum("amount"))["total"] or 0

    salaries_qs, salary_missing = safe_salary_query(cutoff)

    context = {
        "orders": orders_qs.order_by("-order_date"),
        "expenses": expenses_qs,
        "revenue_total": revenue_total,
        "expenses_total": expenses_total,
        "profit_loss": revenue_total - expenses_total,
        "filter_range": filter_range,
        "filter_range_label": dict(RANGE_OPTIONS).get(filter_range, "All Time"),
        "range_options": RANGE_OPTIONS,
        "expenses_missing": expenses_missing,
        "salary_missing": salary_missing,
        "salaries": salaries_qs,
    }

    return render(request, "orders/report.html", context)

def orders_list(request):
    filter_range = request.GET.get("range", "monthly")
    cutoff = get_cutoff(filter_range)

    orders_qs = Order.objects.select_related("customer").prefetch_related("items")
    if cutoff:
        orders_qs = orders_qs.filter(order_date__gte=cutoff)

    order_data = []

    for order in orders_qs:
        items_list = []
        total_items_price = 0

        for item in order.items.all():
            items_list.append(f"{item.item_name} ({item.quantity})")
            total_items_price += item.sub_total()

        order_data.append({
            'id': order.id,
            'name': order.customer.name,
            'phone': order.customer.mobile,
            'address': order.customer.address,
            'items': ", ".join(items_list),
            'price': total_items_price,
            'advance': order.advance_paid,
            'remaining': order.remaining_balance,
            'order_date': order.order_date,
            'total_amount': order.total_amount,
            'is_completed': order.is_completed,
            'status': 'Completed' if order.is_completed else 'Pending'
        })

    return render(request, 'orders/order.html', {
        'orders': order_data,
        'filter_range': filter_range,
        'filter_range_label': dict(RANGE_OPTIONS).get(filter_range, 'All Time'),
        'range_options': RANGE_OPTIONS,
    })
def order_detail(request, order_id):
    order = get_object_or_404(Order, id=order_id)
    balance_form = RemainingBalanceUpdateForm(request.POST or None)

    if request.method == "POST" and balance_form.is_valid():
        new_remaining = balance_form.cleaned_data["remaining_balance"]

        if new_remaining > order.total_amount:
            balance_form.add_error(
                "remaining_balance",
                "Remaining balance cannot be greater than total amount.",
            )
        else:
            order.remaining_balance = new_remaining
            order.advance_paid = order.total_amount - new_remaining
            order.is_completed = new_remaining == 0
            order.save(
                update_fields=["remaining_balance", "advance_paid", "is_completed"]
            )
            return redirect("order-detail", order_id=order.id)
    elif request.method != "POST":
        balance_form = RemainingBalanceUpdateForm(
            initial={"remaining_balance": order.remaining_balance}
        )

    items = order.items.all()

    context = {
        'order': order,
        'items': items,
        'balance_form': balance_form,
    }

    return render(request, 'orders/order_detail.html', context)


def delete_order(request, order_id):
    order = get_object_or_404(Order, id=order_id)
    if request.method == "POST":
        order.delete()
        return redirect("orders")
    context = {"order": order}
    return render(request, "orders/order_confirm_delete.html", context)

try:
    from rest_framework.decorators import api_view
    from rest_framework.response import Response
    from .serializers import OrderSerializer
except ModuleNotFoundError:
    api_view = None
    Response = None
    OrderSerializer = None


if api_view is not None:
    @api_view(["GET"])
    def order_api(request):
        orders = Order.objects.all()
        serializer = OrderSerializer(orders, many=True)
        return Response(serializer.data)
else:
    def order_api(request):
        orders_qs = Order.objects.select_related("customer").prefetch_related("items")
        payload = []
        for order in orders_qs:
            payload.append(
                {
                    "id": order.id,
                    "customer": {
                        "name": order.customer.name,
                        "mobile": order.customer.mobile,
                        "address": order.customer.address,
                    },
                    "order_date": order.order_date.isoformat() if order.order_date else None,
                    "total_amount": float(order.total_amount),
                    "advance_paid": float(order.advance_paid),
                    "remaining_balance": float(order.remaining_balance),
                    "is_completed": order.is_completed,
                    "items": [
                        {
                            "item_name": item.item_name,
                            "quantity": item.quantity,
                            "price_per_unit": float(item.price_per_unit),
                        }
                        for item in order.items.all()
                    ],
                }
            )
        return JsonResponse(payload, safe=False)
