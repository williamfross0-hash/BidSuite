"""App configuration for app.estimating (B18b: connects the bid revision counter; B19b:
registers the T8 and T1 grids; B20a: registers the T5 direct-cost total; B20b: the T5
grid; B21a: the T6 grid, totals and 7.6 checks; B21b: the T9 grid; B22: the T7 grids,
the B3 invitation log and the 7.6 quote place; B24a: AT-S6; B25b: the T11 grid; B81a: the
7.8a upload checks and quote validity; B95: the takeoff quantity lookup and G-12
condition 6)."""

from django.apps import AppConfig
from django.db.models.signals import post_save


class EstimatingConfig(AppConfig):
    name = "app.estimating"
    label = "estimating"

    def ready(self) -> None:
        from app.estimating import (
            addendumdocs,
            bidformgrid,
            bidguarantee,
            capturegates,
            costproposal,
            costsummaryprice,
            estimate,
            estimategrid,
            ethics,
            fascsa,
            latechange,
            los,
            markupgrid,
            markups,
            packagegrid,
            participation,
            partyoutputs,
            phases,
            postgates,
            priceschedule,
            pricingterms,
            proposalletter,
            qualifications,
            quotegrid,
            quotes,
            quotevalidity,
            reconcile,
            refresh,
            registers,
            regulatory,
            release,
            releasegrid,
            releaseterms,
            repricing,
            reviewstages,
            revision,
            riskgrid,
            romestimate,
            romplug,
            schedule,
            scope,
            scopegrids,
            scopeterms,
            setaside,
            statelocal,
            strategies,
            taxtreatment,
            uploadchecks,
            versioncopy,
            versions,
            wagedecisions,
        )

        revision.connect()
        registers.load()  # T8 and T1 grids (B19b)
        estimate.load()  # T5 direct-cost total (B20a)
        estimategrid.load()  # T5 grid (B20b)
        markups.load()  # T6 totals, 7.6 markup vs margin and double recovery (B21a)
        markupgrid.load()  # T6 grid (B21a)
        riskgrid.load()  # T9 grid (B21b)
        quotes.load()  # 7.6 double-recovery quote place (B22)
        quotegrid.load()  # T7 grids and the B3 invitation log (B22)
        strategies.load()  # 7.5 pricing strategies and the 7.5b CostProposal (B23)
        reconcile.load()  # AT-S6 bid-form reconciliation (B24a)
        bidformgrid.load()  # T10 grid (B24b)
        priceschedule.load()  # 7.9 priced bid schedule (B141)
        proposalletter.load()  # 7.10 LT06 proposal letter (B153)
        repricing.load()  # T6 bases, T10 kept up to date, unpriced quotes (B136)
        release.load()  # the 21 T12 release checks (B25a)
        addendumdocs.load()  # release check 1, automatic part, and its hold (B137)
        releasegrid.load()  # T12 grid (B25a)
        packagegrid.load()  # T11 grid (B25b)
        costproposal.load()  # gate G-16 and its hold on steps 6 and 7 (B50)
        postgates.load()  # gates G-9, G-14 and G-15 on the gate list (B100)
        scope.load()  # gate G-12 scope coverage and its hold on step 6 (B54a)
        scopeterms.load()  # release check 15, automatic part (B54b)
        scopegrids.load()  # the nine scope entry grids (B54c)
        romestimate.load()  # 7.4g quote-vs-ROM selection guard on T7 (B55a)
        romplug.load()  # 7.4g plugs: gate G-13, its hold on step 7, release check 16 (B55b)
        capturegates.load()  # gates G-1 thresholds absent and G-2 role not assigned (B57a)
        refresh.load()  # gate G-10 company default changed mid-bid (B57b)
        latechange.load()  # 7.3 late-addendum escalation after record_change (B57c)
        regulatory.load()  # gate G-6 and release check 3's automatic part (B58a)
        releaseterms.load()  # gate G-7, release checks 6, 8, 9 and 12 automatic parts (B58b)
        bidguarantee.load()  # release check 6 against the bid-guarantee rule (B73b, AT-F2)
        pricingterms.load()  # gate G-4, its step 6/7 guards and Missing Inputs (B59a)
        wagedecisions.load()  # gate G-5, its step 3/6/7 guards and T5 wage rates (B59b)
        versions.load()  # gate G-11 and the copy-forward copiers (B59c1)
        schedule.load()  # 7.4e activity schedule: T6 Per Duration source, copier (B60b)
        phases.load()  # G-11 copier for factors and claims (B61b; before B59c2's)
        versioncopy.load()  # G-11 copy-forward of the other version-scoped tables (B59c2)
        ethics.load()  # 5.6 competitor-name QA check (B60b)
        qualifications.load()  # gate G-3, its step 2 guard, release check 14 (B61a)
        partyoutputs.load()  # the per-prime, JV and GMP 7.9 outputs (B63b2)
        statelocal.load()  # 7.4h contract-terms hold on step 3 (B51a)
        participation.load()  # release check 18, automatic part (B51b)
        taxtreatment.load()  # 7.4h tax_treatment Missing Inputs entry (B51b)
        setaside.load()  # gate G-17, release checks 19 and 20 automatic parts (B70a)
        los.load()  # gate G-18 limitations on subcontracting and its step 6 hold (B71a)
        reviewstages.load()  # 7.14 proposal review stages: holds on steps 7 and 8 (B72a)
        fascsa.load()  # release check 21, FASCSA representation and search (B73c, AT-P22)
        quotevalidity.load()  # 7.8a flagged quotes among the open items (B81a, AT-E40)
        from app.takeoff import estimatelinks  # noqa: PLC0415

        costsummaryprice.load()  # CS2d: one price (7.15.3)
        estimatelinks.load()  # T4 quantity lookup for T5 and G-12 condition 6 (B95)
        post_save.connect(  # 7.8a addendum and duplicate detection on upload (B81a, AT-E39)
            uploadchecks.on_upload, sender="core.BidFile", dispatch_uid="estimating_upload_check"
        )
