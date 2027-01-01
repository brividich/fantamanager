"""Stagioni di lega: classifiche, fasi del tetto salariale, Decreto Salvacalcio."""
from decimal import Decimal

from django.db import models

from .league import League
from .participant import Participant


class LeagueRanking(models.Model):
    """Una classifica di lega fotografata in un momento della stagione."""

    class Kind(models.TextChoices):
        MIDSEASON = "mid",   "Metà stagione"
        FINAL     = "final", "Fine stagione"

    class Source(models.TextChoices):
        MANUAL = "manual", "Inserita dall'admin"
        APP    = "app",    "Classifica interna FantaManager"
        REMOTE = "remote", "Letta dal sito di lega"

    league = models.ForeignKey(League, on_delete=models.CASCADE, related_name="rankings")
    season = models.PositiveIntegerField()
    kind = models.CharField(max_length=5, choices=Kind.choices)
    source = models.CharField(max_length=6, choices=Source.choices, default=Source.MANUAL)
    # Id dei partecipanti in ordine di classifica (primo = indice 0).
    order = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-season", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["league", "season", "kind"], name="uniq_ranking_per_season_kind"),
        ]

    def position_of(self, participant_id):
        try:
            return self.order.index(participant_id) + 1
        except ValueError:
            return None


class CapPhase(models.Model):
    """Una fase di mercato (estiva / invernale) ai fini del tetto salariale."""

    class Kind(models.TextChoices):
        SUMMER = "summer", "Fase estiva"
        WINTER = "winter", "Fase invernale"

    league = models.ForeignKey(League, on_delete=models.CASCADE, related_name="cap_phases")
    season = models.PositiveIntegerField()
    kind = models.CharField(max_length=6, choices=Kind.choices)
    started_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.UniqueConstraint(fields=["league", "season", "kind"], name="uniq_cap_phase"),
        ]


class CapEntry(models.Model):
    """Una voce del tetto salariale di una squadra in una stagione."""

    class Kind(models.TextChoices):
        BASE        = "base",     "Tetto base (classifica anno precedente)"
        WINTER      = "winter",   "Fondi invernali (classifica attuale)"
        LOST        = "lost",     "Bonus giocatori persi"
        RENEWALS    = "renewals", "Bonus rinnovi mancati"
        EXTRA       = "extra",    "Extra salary cap (budget convertito)"
        MANUAL      = "manual",   "Rettifica admin"

    phase = models.ForeignKey(CapPhase, on_delete=models.CASCADE, related_name="entries")
    participant = models.ForeignKey(Participant, on_delete=models.CASCADE, related_name="cap_entries")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class DecreeAward(models.Model):
    """Decreto Salvacalcio assegnato (una volta per stagione e tipo)."""

    league = models.ForeignKey(League, on_delete=models.CASCADE, related_name="decree_awards")
    season = models.PositiveIntegerField()
    kind = models.CharField(max_length=5, choices=LeagueRanking.Kind.choices)
    # [{"participant_id", "name", "position", "credits", "euro"}]
    details = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["league", "season", "kind"], name="uniq_decree_per_season_kind"),
        ]


class PrizeAward(models.Model):
    """Premi in fantamilioni (ed euro) di una competizione, assegnati una volta."""

    competition = models.OneToOneField("Competition", on_delete=models.CASCADE, related_name="prize_award")
    league = models.ForeignKey(League, on_delete=models.CASCADE, related_name="prize_awards")
    season = models.PositiveIntegerField()
    # [{"participant_id", "name", "position", "credits", "credited", "euro"}]
    details = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class UefaClubRank(models.Model):
    """Ranking UEFA per club, scaricato da internet (o caricato a mano)."""

    name = models.CharField(max_length=120)
    norm_name = models.CharField(max_length=120, db_index=True)
    country = models.CharField(max_length=60, blank=True)
    position = models.PositiveIntegerField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["position"]


class PastWinner(models.Model):
    """Albo d'oro scritto a mano: un titolo vinto prima di FantaManager, o su un
    altro sito. La squadra può non esserci più: resta il nome."""

    league = models.ForeignKey(League, on_delete=models.CASCADE, related_name="past_winners")
    season = models.CharField(max_length=9)               # «2024/25» (services.history.season_key)
    competition = models.CharField(max_length=80)
    winner_name = models.CharField(max_length=120)
    team = models.ForeignKey("Participant", null=True, blank=True, on_delete=models.SET_NULL, related_name="past_titles")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-season", "id"]
        constraints = [
            models.UniqueConstraint(fields=["league", "season", "competition"], name="uniq_past_winner"),
        ]
