import os

# huggingface_hub reads this once, when first imported, so it is set as soon as
# any part of Deban is loaded.
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

APP_NAME = "Deban"
APP_VERSION = "1.0.3"
