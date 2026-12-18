"""app.ai configuration. B28b: ready() connects the 7.8 offer made when an addendum is
recorded (a new ChangeEvent with trigger Addendum offers EST-13; no AI call). B66: the change
log keeps no Ask AI text (10.6 1, 6; the redaction is in app.core.audit.REDACTED since B29a).
B29a: ready() registers EST-01 and EST-05 and their record writers (esttasks.load); B29b
EST-02 to EST-04 (steponetasks.load); B30a EST-06 to EST-08 (midtasks.load) and the EST-08
offer when a T2 document of type Quote is added; B30b EST-09 to EST-11 (latetasks.load) and the
EST-09 offer when a T7 quote row is added. B30c: EST-12 to EST-14 (packagetasks.load); EST-13 is
offered by tasks.offer_on_change. B56: EST-15 (romtask.load) and its offer when an item is assigned
to a Subcontract, Supplier or Service quote package. B33b: SVC-01 (svctask.load), started from its
button only. B41a: TKO-01 and TKO-02 (tkotasks.load) and the TKO-01 offer when a drawing file is
registered. B41b: TKO-03 (tkocount.load), started from the viewer's symbol count button. B64b:
TKO-04 (tkoscan.load), started from the AI page with a package chosen. B46a: PUR-01 and PUR-02
(purtasks.load), started from their buttons only. B49b: EST-16 (awardtask.load) and its offer
when an award document is linked to the award setup. B52c: PUR-06 (awarddraft.load), offered
for one package by awarddraft.offer_draft, with its package scope in the gateway. B75d: PUR-07
(termstask.load) and its offer when a package's terms are first recorded. B78a: EST-18
(wagetask.load) and its offer when a T2 wage determination or state rate sheet is added; EST-19
and EST-20 (notestask.load), EST-19 started from Draft RFI beside a Missing Inputs line and
EST-20 offered when T2 meeting or site-visit notes are added. B78b: EST-21 (costtask.load),
offered when a T5 line is saved with no cost code; EST-22 and EST-24 (drafttasks.load), EST-22
offered when the Package step starts, EST-24 when a closed bid's closeout record holds a
debrief or its award setup links an award document. B79c: EST-23 (messagetask.load), started
from the Supplier messages tab's draft button per invitation (its hooks are registered there).
B80a: TKO-05 (spectask.load), started from the AI page on a chosen T2 document. B80b: TKO-06
(sheetchangetask.load), offered when a sheet is replaced by a revision; each proposed row also
lands as a sheet_change row (sheetchangetask.land). B81c: PUR-08 (submittaltask.load), started
from the AI page on a file attached to a submittal; its gateway scope check is registered there.
B87: the production gateway factory (app.ai.production.install) when the settings ask.
B106: doctext.load() fills the text registries from the bid's PDF files."""

from django.apps import AppConfig
from django.db.models.signals import post_save


class AiConfig(AppConfig):
    name = "app.ai"
    label = "ai"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from app.ai import (
            awarddraft,
            awardtask,
            changetask,
            costtask,
            doctext,
            drafttasks,
            esttasks,
            latetasks,
            messagetask,
            midtasks,
            notestask,
            packagetasks,
            purtasks,
            romtask,
            sheetchangetask,
            spectask,
            steponetasks,
            submittaltask,
            svctask,
            tasks,
            termstask,
            tkocount,
            tkoscan,
            tkotasks,
            wagetask,
        )

        esttasks.load()
        steponetasks.load()
        midtasks.load()
        latetasks.load()
        packagetasks.load()
        romtask.load()
        svctask.load()
        tkotasks.load()
        tkocount.load()
        tkoscan.load()
        purtasks.load()
        awardtask.load()
        awarddraft.load()
        changetask.load()
        termstask.load()
        wagetask.load()
        notestask.load()
        costtask.load()
        drafttasks.load()
        messagetask.load()
        spectask.load()
        sheetchangetask.load()
        submittaltask.load()
        doctext.load()  # B106: text from the bid's files for the task slots
        post_save.connect(
            tasks.offer_on_change, sender="estimating.ChangeEvent", dispatch_uid="ai_offer_est13"
        )
        post_save.connect(  # B81a (7.8a): a proposed addendum or revision on upload
            tasks.offer_on_upload,
            sender="estimating.UploadCheck",
            dispatch_uid="ai_offer_est13_upload",
        )
        post_save.connect(
            midtasks.offer_on_quote, sender="estimating.Document", dispatch_uid="ai_offer_est08"
        )
        post_save.connect(
            latetasks.offer_on_level, sender="estimating.QuoteLevel", dispatch_uid="ai_offer_est09"
        )
        post_save.connect(
            tkotasks.offer_on_sheet, sender="takeoff.Sheet", dispatch_uid="ai_offer_tko01"
        )
        post_save.connect(
            sheetchangetask.offer_on_revision, sender="takeoff.Sheet", dispatch_uid="ai_offer_tko06"
        )
        post_save.connect(
            sheetchangetask.land, sender="ai.AiReviewRow", dispatch_uid="ai_land_tko06"
        )
        post_save.connect(
            romtask.offer_on_assignment,
            sender="estimating.ScopeAssignment",
            dispatch_uid="ai_offer_est15",
        )
        post_save.connect(
            awardtask.offer_on_award, sender="estimating.AwardSetup", dispatch_uid="ai_offer_est16"
        )
        post_save.connect(
            changetask.offer_on_change,
            sender="estimating.ContractChange",
            dispatch_uid="ai_offer_est17",
        )
        post_save.connect(
            termstask.offer_on_terms,
            sender="purchasing.PackageTerms",
            dispatch_uid="ai_offer_pur07",
        )
        post_save.connect(
            wagetask.offer_on_document, sender="estimating.Document", dispatch_uid="ai_offer_est18"
        )
        post_save.connect(
            notestask.offer_on_notes, sender="estimating.Document", dispatch_uid="ai_offer_est20"
        )
        post_save.connect(
            costtask.offer_on_line, sender="estimating.EstimateLine", dispatch_uid="ai_offer_est21"
        )
        post_save.connect(
            drafttasks.offer_on_step, sender="estimating.BidStep", dispatch_uid="ai_offer_est22"
        )
        post_save.connect(
            drafttasks.offer_on_closeout,
            sender="estimating.CloseoutRecord",
            dispatch_uid="ai_offer_est24_closeout",
        )
        post_save.connect(
            drafttasks.offer_on_award,
            sender="estimating.AwardSetup",
            dispatch_uid="ai_offer_est24_award",
        )
        # B87: the production gateway (app.ai.production), unless the settings turn it off.
        from django.conf import settings

        if getattr(settings, "BIDSUITE_AI_PRODUCTION_GATEWAY", False):
            from app.ai import production

            production.install()
