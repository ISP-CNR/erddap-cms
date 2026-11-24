"""
Publish ONE dataset: its block in the live datasets.xml is replaced with the
saved file, and ERDDAP is told to reload only that dataset.

The ordinary Publish (api.reload) recompiles datasets.xml from every file in
active/, so it also puts online what other people saved but did not publish
yet. The ISO export needs this dataset online as saved (it reads the metadata
from ERDDAP), without side effects on the others: hence this module.

The live datasets.xml is the concatenation of the files in active/
(compile_datasets_xml.sh), so a dataset's live block is found by its
datasetID and compared with the one in its file.
"""
import os
import re
import time

import xmltodict

LIVE_DATASETS_XML = "/usr/local/tomcat/content/erddap/datasets.xml"
FLAG_DIR = "/erddapData/flag"


class NotPublished(Exception):
  """The dataset has no block in the live datasets.xml (never published)."""


class ReloadFailed(Exception):
  """ERDDAP did not load the dataset as saved."""


_TAG = re.compile(r'<(/?)dataset\b[^>]*?(/?)>')


def dataset_block(text, dataset_id):
  """(start, end) of the <dataset datasetID="..."> element in text, nested
  child datasets included; None when it is not there. Commented-out copies
  are skipped."""
  comments = [(m.start(), m.end()) for m in re.finditer(r'<!--.*?-->', text, re.S)]
  def in_comment(pos):
    return any(s <= pos < e for s, e in comments)

  opening = re.compile(r'<dataset\b[^>]*\bdatasetID\s*=\s*["\']' + re.escape(dataset_id) + r'["\'][^>]*>')
  for m in opening.finditer(text):
    if in_comment(m.start()):
      continue
    if m.group(0).endswith('/>'):
      return m.start(), m.end()
    depth = 0
    for t in _TAG.finditer(text, m.start()):
      if in_comment(t.start()):
        continue
      closing, selfclosing = t.group(1), t.group(2)
      if selfclosing:
        continue
      depth += -1 if closing else 1
      if depth == 0:
        return m.start(), t.end()
    return None   # not closed: broken XML
  return None


def has_unpublished_changes(file_text, live_text, dataset_id):
  """True when the saved file differs from what ERDDAP was given; raises
  NotPublished when the live datasets.xml has no such dataset."""
  live = dataset_block(live_text, dataset_id)
  if live is None:
    raise NotPublished(dataset_id)
  saved = dataset_block(file_text, dataset_id)
  if saved is None:
    return True
  return file_text[saved[0]:saved[1]] != live_text[live[0]:live[1]]


def replace_block(live_text, file_text, dataset_id):
  """live_text with this dataset's block replaced by the one in file_text."""
  live = dataset_block(live_text, dataset_id)
  if live is None:
    raise NotPublished(dataset_id)
  saved = dataset_block(file_text, dataset_id)
  if saved is None:
    raise ValueError(f"no <dataset datasetID=\"{dataset_id}\"> in the saved file")
  return live_text[:live[0]] + file_text[saved[0]:saved[1]] + live_text[live[1]:]


# --- what ERDDAP must show once the saved file is loaded -------------------
#
# The global attributes the ISO export reads, plus the variables'
# standard_names (its keywords). Only what the file itself sets in
# <addAttributes> can be checked: the rest comes from the data files.
ISO_GLOBALS = (
  'title', 'summary', 'license', 'keywords', 'institution', 'infoUrl',
  'creator_name', 'creator_email', 'contributor_name', 'contributor_email',
  'contributor_institution', 'publisher_name', 'publisher_url', 'doi',
  'metadata_link',
)


def _norm(value):
  if value is None:
    return None
  value = str(value)
  # ERDDAP's .csv writes newlines and non-ASCII characters as escapes
  value = value.replace('\\n', '\n').replace('\\"', '"')
  value = re.sub(r'\\u([0-9a-fA-F]{4})', lambda m: chr(int(m.group(1), 16)), value)
  value = value.encode('utf-16', 'surrogatepass').decode('utf-16')
  return " ".join(value.split())


def _atts(node):
  """{name: text} of an <addAttributes> node; an att set to "null" (ERDDAP's
  way to remove one) maps to None."""
  result = {}
  if not isinstance(node, dict):
    return result
  for att in node.get('att') or []:
    if not isinstance(att, dict) or '@name' not in att:
      continue
    text = att.get('#text')
    result[att['@name']] = None if text is None or text.strip() == 'null' else _norm(text)
  return result


def expected_metadata(file_text):
  """{key: value} ERDDAP must serve for this saved file: ('NC_GLOBAL', name)
  for global attributes, (variable, 'standard_name') for variables."""
  d = xmltodict.parse(file_text, force_list=('att', 'dataVariable', 'axisVariable'))['dataset']
  expected = {}
  globals_ = _atts(d.get('addAttributes'))
  for name in ISO_GLOBALS:
    if name in globals_:
      expected[('NC_GLOBAL', name)] = globals_[name]
  for var in (d.get('dataVariable') or []) + (d.get('axisVariable') or []):
    if not isinstance(var, dict):
      continue
    name = var.get('destinationName') or var.get('sourceName')
    atts = _atts(var.get('addAttributes'))
    if name and 'standard_name' in atts:
      expected[(name, 'standard_name')] = atts['standard_name']
  return expected


def served_metadata(info):
  """The same keys from ERDDAP's info (the DataFrame of info/<id>/index.csv)."""
  served = {}
  for _, row in info.iterrows():
    if row['Row Type'] != 'attribute':
      continue
    value = row['Value']
    served[(row['Variable Name'], row['Attribute Name'])] = None if value != value else _norm(value)   # NaN: empty
  return served


def _loose(value):
  # ERDDAP's .csv puts a backslash before some characters ("Ny-\Ålesund")
  return " ".join((value or "").replace("\\", "").split())


def _keyword_set(value):
  return {k.strip().lower() for k in re.split(r'[,;]', _loose(value)) if k.strip()}


def _same(key, saved, served):
  if key[1] == 'standard_name':
    # ERDDAP serves standard_names in lower case
    return _loose(saved).lower() == _loose(served).lower()
  if key == ('NC_GLOBAL', 'keywords'):
    # ERDDAP splits on ";" too, sorts the keywords, changes the case of the
    # GCMD ones and may add some of its own: every saved keyword must be there
    return _keyword_set(saved) <= _keyword_set(served)
  return _loose(saved) == _loose(served)


def mismatches(expected, served):
  """Keys whose served value is not the saved one."""
  return sorted(k for k, v in expected.items() if not _same(k, v, served.get(k)))


# --- publishing ------------------------------------------------------------

def write_live_block(file_text, dataset_id, live_path=LIVE_DATASETS_XML):
  """Put the saved block into the live datasets.xml; False when it was
  already there."""
  with open(live_path) as f:
    live_text = f.read()
  new_text = replace_block(live_text, file_text, dataset_id)
  if new_text == live_text:
    return False
  # written in place, like compile_datasets_xml.sh does (keeps tomcat's ownership)
  with open(live_path, 'w') as f:
    f.write(new_text)
  return True


def touch_flag(dataset_id, flag_dir=FLAG_DIR):
  if not re.fullmatch(r'[A-Za-z0-9_\-]+', dataset_id):
    raise ValueError(f"invalid datasetID {dataset_id!r}")
  with open(os.path.join(flag_dir, dataset_id), 'a'):
    pass


def wait_until_loaded(dataset_id, file_text, get_info, flag_dir=FLAG_DIR,
                      timeout=120, grace=30, interval=2, sleep=time.sleep, clock=time.monotonic):
  """Wait for ERDDAP to take the flag and serve the saved metadata.

  get_info(dataset_id) returns ERDDAP's info DataFrame, or raises when ERDDAP
  does not serve the dataset. Returns (info, differs): differs lists what
  still looks different once ERDDAP has served the dataset for `grace`
  seconds after taking the flag (ERDDAP rewrites some values in ways the
  comparison may not foresee: that must not block the export). Raises
  ReloadFailed when ERDDAP dropped the dataset or never took the flag."""
  expected = expected_metadata(file_text)
  flag = os.path.join(flag_dir, dataset_id)
  deadline = clock() + timeout
  taken_at = None
  missing = 0
  while clock() < deadline:
    if not os.path.exists(flag):   # ERDDAP has taken the flag
      if taken_at is None:
        taken_at = clock()
      try:
        info = get_info(dataset_id)
      except Exception:
        info = None
      if info is None:
        # a dataset that fails to load is removed from ERDDAP; one miss can be
        # a request falling at the moment it is replaced
        missing += 1
        if missing >= 3:
          raise ReloadFailed(f"ERDDAP could not load {dataset_id}: run Validate on the edit page to see why.")
      else:
        missing = 0
        differs = mismatches(expected, served_metadata(info))
        if not differs or clock() - taken_at >= grace:
          return info, differs
    sleep(interval)
  if taken_at is None:
    raise ReloadFailed(f"ERDDAP has not started reloading {dataset_id} after {timeout} s: retry later.")
  raise ReloadFailed(f"ERDDAP could not load {dataset_id}: run Validate on the edit page to see why.")
