"""python -m hideseek  -> serves the game on http://localhost:8000"""
import copy
import os

import uvicorn
from uvicorn.config import LOGGING_CONFIG

if __name__ == "__main__":
    # the game's own logger (startup timings, replay notes) prints alongside uvicorn's
    log_config = copy.deepcopy(LOGGING_CONFIG)
    log_config["loggers"]["hideseek"] = {"handlers": ["default"], "level": "INFO", "propagate": False}
    uvicorn.run("hideseek.server:app", host=os.environ.get("HOST", "0.0.0.0"),
                port=int(os.environ.get("PORT", "8000")), log_level="info", log_config=log_config)
