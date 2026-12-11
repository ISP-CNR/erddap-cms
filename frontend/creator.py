"""The dataset creator (ACDD creator_name / creator_type / creator_email)."""

# ACDD creator_type values. institution and group are organisations, a
# position is a role (e.g. "Data manager"); a missing or unknown value is a
# person, as for every dataset written before the CMS asked for the type.
ORGANISATION_TYPES = ("institution", "group")
CREATOR_TYPES = ("person",) + ORGANISATION_TYPES + ("position",)


def creator_kind(creator_type):
  """'organisation', 'position' or 'person' for an ACDD creator_type."""
  value = (creator_type or "").strip().lower() if isinstance(creator_type, str) else ""
  if value in ORGANISATION_TYPES:
    return "organisation"
  if value == "position":
    return "position"
  return "person"


def creator_name_error(name, email=""):
  """Why creator_name / creator_email cannot be saved, or None.

  The creator is one person or one organisation: several names separated by
  ";" became a single author holding all of them, in the ISO record and on
  DataCite. The other people belong in contributor_name."""
  for field, value in (("creator_name", name), ("creator_email", email)):
    if isinstance(value, str) and ";" in value:
      return (f"{field} must hold one person or one organisation, not a list "
              f"(got {value.strip()!r}): put the other people in contributor_name")
  return None
