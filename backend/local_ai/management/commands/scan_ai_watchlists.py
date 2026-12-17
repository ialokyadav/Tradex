import json
import os
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.serializers.json import DjangoJSONEncoder

from market.models import WatchlistItem
from market.services import MarketDataError
from local_ai.models import AgentRiskSettings, AgentScanRun
from local_ai.execution import run_paper_cycle
from local_ai.services import scan_provider_market, build_agent_run_report


class Command(BaseCommand):
    help = "Run opt-in TradeX Local AI watchlist scans for users who enabled monitoring."

    def handle(self, *args, **options):
        lock_path = Path(settings.BASE_DIR) / ".local_ai_watchlist_worker.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+") as lock_file:
            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write("0")
                lock_file.flush()
            lock_file.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (OSError, BlockingIOError):
                self.stdout.write("Another Local AI watchlist worker is already running.")
                return

            try:
                checked = saved = skipped = unavailable = 0
                settings_rows = AgentRiskSettings.objects.filter(
                    ai_watchlist_monitor_enabled=True
                ).select_related("user").order_by("user_id")
                for preference in settings_rows.iterator():
                    user = preference.user
                    symbols = list(
                        WatchlistItem.objects.filter(user=user)
                        .order_by("symbol").values_list("symbol", flat=True)[:50]
                    )
                    if not symbols:
                        skipped += 1
                        continue
                    checked += 1
                    try:
                        scan = scan_provider_market(
                            preference.ai_watchlist_provider,
                            preference.ai_watchlist_interval,
                            symbols,
                            min(len(symbols), 40),
                        )
                        report = build_agent_run_report(
                            scan, min_score=preference.ai_watchlist_min_score
                        )
                        report["scan_scope"] = "USER_WATCHLIST"
                        report["symbols_scanned"] = symbols[:40]
                        report["paper_execution"] = run_paper_cycle(user, scan, min_score=preference.ai_watchlist_min_score)
                        snapshot = json.loads(json.dumps(report, cls=DjangoJSONEncoder))
                        AgentScanRun.objects.create(
                            user=user,
                            provider=preference.ai_watchlist_provider,
                            interval=preference.ai_watchlist_interval,
                            scan_scope="USER_WATCHLIST",
                            symbols=symbols[:40],
                            report=snapshot,
                        )
                        saved += 1
                    except (MarketDataError, ValueError, TypeError, OverflowError) as exc:
                        unavailable += 1
                        self.stderr.write(f"User {user.pk} watchlist scan unavailable: {exc}")

                self.stdout.write(self.style.SUCCESS(
                    "Local AI watchlist monitor complete: "
                    f"checked={checked}, saved={saved}, empty_watchlists={skipped}, unavailable={unavailable}."
                ))
            finally:
                if os.name == "nt":
                    import msvcrt
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
