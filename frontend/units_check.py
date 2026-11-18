"""Check variable units with UDUNITS (cf_units), the unit library CF uses.

Only warnings: a wrong unit is still information ("Wm-2" says what is
meant), so the CMS never empties or rewrites it, it only says what looks
wrong and proposes a fix.
"""
import re

from cf_units import Unit

import standardnames

# canonical units of every CF standard name, aliases included
CANONICAL_UNITS = {}
for _name, _entry in standardnames.CF_STANDARD_NAMES.items():
  CANONICAL_UNITS[_name] = _entry['canonical_units']
  for _alias in _entry['alias']:
    CANONICAL_UNITS.setdefault(_alias, _entry['canonical_units'])

# ERDDAP time formats for String time columns ("yyyy-MM-dd'T'HH:mm:ss'Z'",
# "dd/MM/yyyy"...): not UDUNITS, ERDDAP reads them itself
_TIME_FORMAT = re.compile(r"yy|'T'|HH:", re.I)


def _parse(units):
  try:
    return Unit(units)
  except Exception:
    return None


def _compatible(unit, canonical):
  if not canonical:
    return True
  if unit.is_time_reference():
    # "seconds since 1970-01-01": a time coordinate, canonical units "s"
    return _parse(canonical) is not None and _parse(canonical).is_convertible(Unit('s'))
  canonical_unit = _parse(canonical)
  return canonical_unit is None or unit.is_convertible(canonical_unit)


def _candidates(units):
  """Likely intended spellings: "ms-1" -> "m s-1", "Wm-2" -> "W m-2",
  "degree N" -> "degree", "deg C" -> "degree_C"."""
  seen = []
  def add(c):
    c = c.strip()
    if c and c != units and c not in seen:
      seen.append(c)
  add(re.sub(r'(?i)^(deg|degree|degrees)\s*c$', 'degree_C', units))
  # a trailing word that is not part of the unit ("degree N")
  if ' ' in units:
    add(units.rsplit(' ', 1)[0])
  # a space missing between two units ("ms-1", "Wm-2"): try every split
  # point inside a word, keeping it only if both halves are units themselves
  for i in range(1, len(units)):
    if units[i - 1] != ' ' and units[i] != ' ':
      left = units[:i].rsplit(' ', 1)[-1]
      right = units[i:].split(' ', 1)[0]
      if _parse(left) is not None and _parse(right) is not None:
        add(units[:i] + ' ' + units[i:])
  return seen


def check(units, standard_name=None):
  """Returns None if the units look right, else {"message", "suggestion"}."""
  units = (units or '').strip()
  if not units or units == 'null' or _TIME_FORMAT.search(units):
    return None
  canonical = CANONICAL_UNITS.get((standard_name or '').strip())
  unit = _parse(units)
  if unit is not None and _compatible(unit, canonical):
    return None

  suggestion = None
  for candidate in _candidates(units):
    parsed = _parse(candidate)
    if parsed is not None and _compatible(parsed, canonical):
      suggestion = candidate
      break

  if unit is None:
    message = f'"{units}" is not a valid UDUNITS unit.'
  else:
    message = (f'"{units}" does not match standard_name {standard_name}, '
               f'which needs units convertible to "{canonical}".')
  if not suggestion and canonical:
    message += f' Expected units like "{canonical}".'
  return {"message": message, "suggestion": suggestion}
