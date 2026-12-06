import os
# Never contact Discord from tests, even when a bot token exists in the environment.
os.environ["MH_GUILD_LOOKUP"] = "0"
