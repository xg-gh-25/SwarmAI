"""The weather Bot's names and what it may do in the person's name: data only, no import
(``core.bots.manifest`` says what each means)."""

#: a Bot of its own, listed once it is used
IDS = ("weather",)
PLACE = 15

#: what it keeps; ``work`` in each place's folder is removed after a wake
PRIVATE_DIRS = {"Services/weather": ("*/work",)}

#: a Bot of the person's can read the forecast; what is done with it is this plugin's own
INPUTS = {"forecast": {"add": True, "work": "watch", "keys": ("places",)}}

#: messages of weather stations are this Bot's, never the Inbox's
SOURCES = {"station": {"module": "bot_plugins.weather.station", "label": ("Weather stations", "气象站")}}

ACTIONS = {
    "note_storm": {"work": "watch"},
    "warn_friends": {"work": "watch", "as_you": True, "choice": "warn",
                     "held": "warning your friends is yours: the words are kept for you"},
}
CHOICES = {"warn": {"file": "warn.json", "stops": True, "missing_is_change": True, "words": "whether it warns your friends"}}
RECORDS = ("storm",)
