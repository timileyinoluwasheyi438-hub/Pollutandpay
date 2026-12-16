import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils.text import slugify
from django.utils import timezone
# key, name, description, naira per tonne (edit here or move to a DB table later)
RATES = [
    ("hazardous", "Hazardous & chemical waste", "Corrosive, toxic, reactive or ignitable waste requiring controlled treatment.", 150000),
    ("ewaste", "Electronic waste", "End-of-life electrical and electronic equipment.", 120000),
    ("effluent", "Liquid effluent & sludge", "Treated and untreated effluent, sludge and oily water discharges.", 95000),
    ("industrial", "Industrial process waste", "Non-hazardous residues from manufacturing, mining and processing plants.", 80000),
    ("combustion", "Combustion & air emissions", "Ash, flue residues and combustion by-products from stacks and generators.", 70000),
    ("plastic", "Plastic & packaging waste", "Post-industrial plastics, films and packaging placed on the market.", 50000),
]
RATE_MAP = {k: Decimal(v) for k, _, _, v in RATES}


class Declaration(models.Model):
    UNPAID, SETTLED = "unpaid", "settled"
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="declarations")
    ref = models.CharField(max_length=20, unique=True, editable=False)
    category = models.CharField(max_length=20, choices=[(k, n) for k, n, _, _ in RATES])
    facility = models.CharField(max_length=160)
    period_from = models.DateField()
    period_to = models.DateField()
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    notes = models.TextField(blank=True)
    levy = models.DecimalField(max_digits=14, decimal_places=2, editable=False, default=0)
    status = models.CharField(max_length=10, default=UNPAID)
    paystack_ref = models.CharField(max_length=80, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def save(self, *a, **kw):
        if not self.ref:
            self.ref = "PNP-" + uuid.uuid4().hex[:8].upper()
        self.levy = (self.quantity * RATE_MAP[self.category]).quantize(Decimal("0.01"))
        super().save(*a, **kw)

    def __str__(self):
        return self.ref
class State(models.Model):
    name = models.CharField(max_length=60, unique=True)
    slug = models.SlugField(unique=True, blank=True)
    cover_url = models.URLField(blank=True, help_text="Cloudinary image link for the state box")
    blurb = models.CharField(max_length=160, blank=True)
    video_url = models.URLField(blank=True, help_text="Cloudinary video link")
    video_poster_url = models.URLField(blank=True, help_text="Optional thumbnail image link")
    video_title = models.CharField(max_length=120, blank=True)
    active = models.BooleanField(default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def save(self, *a, **kw):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*a, **kw)

    def __str__(self):
        return self.name


class Article(models.Model):
    NEWS, EXPLAINER = "news", "explainer"
    kind = models.CharField(max_length=10, default=NEWS, choices=[(NEWS, "News"), (EXPLAINER, "Explainer (our own writing)")])
    state = models.ForeignKey(State, null=True, blank=True, on_delete=models.CASCADE, related_name="articles", help_text="Leave empty for explainers")
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=90, unique=True, blank=True)
    source_name = models.CharField(max_length=80, blank=True, help_text="e.g. VON, Eggonnews")
    source_url = models.URLField(blank=True, help_text="Link to the original story")
    summary = models.TextField(help_text="1-2 sentences in your own words")
    body = models.TextField(blank=True, help_text="Full text, only for our own writing. Start a heading with ## and leave a blank line between paragraphs")
    image_url = models.URLField(blank=True, help_text="Cloudinary image link")
    date = models.DateField(default=timezone.localdate)
    published = models.BooleanField(default=True)

    class Meta:
        ordering = ["-date", "-id"]

    def save(self, *a, **kw):
        if not self.slug:
            base = slugify(self.title)[:70] or "article"
            self.slug = base
            if Article.objects.filter(slug=base).exists():
                self.slug = f"{base}-{uuid.uuid4().hex[:5]}"
        super().save(*a, **kw)

    def __str__(self):
        return self.title


    