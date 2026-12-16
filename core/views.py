import hashlib
import hmac
import json
import uuid
from decimal import Decimal, ROUND_HALF_UP

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator, validate_email
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.html import escape
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
import requests
import resend

from .models import RATES, Declaration, State, Article

PAYSTACK = "https://api.paystack.co/transaction"
_URL_VALIDATOR = URLValidator(schemes=["http", "https"])


def notify(subject, html):
    """Email the operator via Resend. Never breaks the request."""
    if not settings.RESEND_API_KEY or not settings.NOTIFY_EMAIL:
        return
    try:
        resend.api_key = settings.RESEND_API_KEY
        resend.Emails.send({
            "from": settings.MAIL_FROM,
            "to": [settings.NOTIFY_EMAIL],
            "subject": subject,
            "html": html,
        })
    except Exception:
        pass


def _safe_redirect_target(raw_url, fallback="/"):
    if not raw_url:
        return fallback
    if raw_url.startswith("/") and not raw_url.startswith("//"):
        return raw_url
    try:
        _URL_VALIDATOR(raw_url)
        return raw_url
    except ValidationError:
        return fallback


def _mark_settled_if_unpaid(declaration_id, paystack_ref=""):
    """Settle an unpaid declaration once and return True only if it transitioned now."""
    with transaction.atomic():
        qs = Declaration.objects.select_for_update().filter(
            pk=declaration_id,
            status=Declaration.UNPAID,
        )
        updates = {"status": Declaration.SETTLED}
        if paystack_ref:
            updates["paystack_ref"] = paystack_ref
        updated = qs.update(**updates)
        return updated == 1


class DeclarationForm(forms.ModelForm):
    class Meta:
        model = Declaration
        fields = ["category", "facility", "period_from", "period_to", "quantity", "notes"]
        widgets = {
            "period_from": forms.DateInput(attrs={"type": "date"}),
            "period_to": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }


def page(template):
    return lambda request: render(request, f"core/{template}.html")


def contact(request):
    if request.method == "POST":
        raw_name = request.POST.get("name", "").strip()
        raw_email = request.POST.get("email", "").strip()
        raw_msg = request.POST.get("message", "").strip()

        try:
            validate_email(raw_email)
        except ValidationError:
            messages.error(request, "Please enter a valid email address.")
            return redirect("contact")

        if not raw_name or not raw_msg:
            messages.error(request, "Please fill in your name and message.")
            return redirect("contact")

        n, e, m = escape(raw_name), escape(raw_email), escape(raw_msg)
        notify(f"Website enquiry from {n}", f"<p><b>{n}</b> ({e})</p><p>{m}</p>")
        messages.success(request, "Message sent. We will reply by email.")
        return redirect("contact")
    return render(request, "core/contact.html")


@require_POST
def subscribe(request):
    target = _safe_redirect_target(request.META.get("HTTP_REFERER"), "/")
    raw_email = request.POST.get("email", "").strip()

    try:
        validate_email(raw_email)
    except ValidationError:
        messages.error(request, "Please enter a valid email address.")
        return redirect(target)

    notify("Newsletter signup", f"<p>{escape(raw_email)}</p>")
    messages.success(request, "Subscribed. Thank you.")
    return redirect(target)


@csrf_exempt
@require_POST
def paystack_webhook(request):
    if not settings.PAYSTACK_SECRET_KEY:
        return HttpResponse(status=500)

    sig = request.headers.get("x-paystack-signature", "")
    calc = hmac.new(settings.PAYSTACK_SECRET_KEY.encode(), request.body, hashlib.sha512).hexdigest()
    if not hmac.compare_digest(sig, calc):
        return HttpResponse(status=400)

    try:
        ev = json.loads(request.body)
    except ValueError:
        return HttpResponse(status=400)

    if ev.get("event") == "charge.success":
        data = ev.get("data") or {}
        ref = data.get("reference")
        if ref:
            d = Declaration.objects.filter(paystack_ref=ref).first()
            if d and _mark_settled_if_unpaid(d.pk, paystack_ref=ref):
                user_email = escape(d.user.email or "")
                notify(
                    f"Levy paid {d.ref}",
                    f"<p>{user_email} paid ₦{d.levy} for {d.ref} (webhook).</p>",
                )

    return HttpResponse(status=200)


@login_required
def dashboard(request):
    form = DeclarationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.save(commit=False)
        d.user = request.user
        d.save()
        user_email = escape(request.user.email or "")
        notify(
            f"New declaration {d.ref}",
            f"<p>{user_email} filed {d.ref}: {d.get_category_display()}, {d.quantity} t, levy ₦{d.levy}.</p>",
        )
        messages.success(request, f"Declaration {d.ref} filed. Pay the levy to settle it.")
        return redirect("dashboard")

    qs = request.user.declarations.all()
    paid = qs.filter(status=Declaration.SETTLED).aggregate(s=Sum("levy"))["s"] or Decimal("0.00")
    due = qs.filter(status=Declaration.UNPAID).aggregate(s=Sum("levy"))["s"] or Decimal("0.00")
    return render(
        request,
        "core/dashboard.html",
        {
            "form": form,
            "items": qs,
            "count": qs.count(),
            "paid": paid,
            "due": due,
            "rates": {k: r for k, _, _, r in RATES},
        },
    )


@login_required
@require_POST
def pay(request, ref):
    d = get_object_or_404(Declaration, ref=ref, user=request.user, status=Declaration.UNPAID)
    if not settings.PAYSTACK_SECRET_KEY or not request.user.email:
        messages.error(request, "Payment service is not configured.")
        return redirect("dashboard")

    amount_kobo = int((d.levy * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    tx_ref = f"{d.ref}-{uuid.uuid4().hex[:6]}"

    try:
        resp = requests.post(
            f"{PAYSTACK}/initialize",
            timeout=20,
            headers={"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"},
            json={
                "email": request.user.email,
                "amount": amount_kobo,
                "reference": tx_ref,
                "callback_url": request.build_absolute_uri("/pay/callback/"),
            },
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        messages.error(request, "Could not start payment. Try again.")
        return redirect("dashboard")

    auth_url = (payload.get("data") or {}).get("authorization_url")
    returned_ref = (payload.get("data") or {}).get("reference") or tx_ref
    if payload.get("status") and auth_url:
        d.paystack_ref = returned_ref
        d.save(update_fields=["paystack_ref"])
        return redirect(auth_url)

    messages.error(request, "Could not start payment. Try again.")
    return redirect("dashboard")


@login_required
def pay_callback(request):
    ref = request.GET.get("reference", "").strip()
    if not ref or not settings.PAYSTACK_SECRET_KEY:
        messages.error(request, "Payment not confirmed.")
        return redirect("dashboard")

    try:
        resp = requests.get(
            f"{PAYSTACK}/verify/{ref}",
            timeout=20,
            headers={"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"},
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception:
        messages.error(request, "Payment not confirmed.")
        return redirect("dashboard")

    d = Declaration.objects.filter(paystack_ref=ref, user=request.user).first()
    if d and (payload.get("data") or {}).get("status") == "success":
        newly_settled = _mark_settled_if_unpaid(d.pk, paystack_ref=ref)
        if newly_settled:
            user_email = escape(request.user.email or "")
            notify(
                f"Levy paid {d.ref}",
                f"<p>{user_email} paid ₦{d.levy} for {d.ref}.</p>",
            )
        messages.success(request, f"{d.ref} settled. Thank you.")
    else:
        messages.error(request, "Payment not confirmed.")
    return redirect("dashboard")
def articles(request):
    return render(request, "core/articles.html", {
        "states": State.objects.filter(active=True),
        "explainers": Article.objects.filter(kind=Article.EXPLAINER, published=True),
    })


def state_page(request, slug):
    state = get_object_or_404(State, slug=slug, active=True)
    news = state.articles.filter(published=True)
    return render(request, "core/state.html", {"state": state, "news": news})


def article_detail(request, slug):
    a = get_object_or_404(Article, slug=slug, published=True)
    return render(request, "core/article_detail.html", {"article": a})