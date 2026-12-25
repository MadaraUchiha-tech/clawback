"""The app for hosts that import it instead of running ``python -m clawback serve``, such as Vercel."""

from clawback.config import Settings
from clawback.web.app import create_app, set_up_logs

set_up_logs()
app = create_app(Settings.from_env())
