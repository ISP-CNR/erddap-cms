var textArea = document.getElementById('editor');

// textArea is null when XML tab is not shown (user view)
if(textArea) {
  var myCodeMirror = CodeMirror.fromTextArea(textArea, {
    lineNumbers: true
  });
  
  // to fix code mirror not showing up until clicked
  var tabEl = document.querySelector('#nav-xml-tab')
  tabEl.addEventListener('shown.bs.tab', function (event) {
    myCodeMirror.refresh();
  })
}

// get the dataset metadata as a JS object
const datasetObj = dataset;

// ERDDAP reads an <att> without type= as a String, and refuses a String
// scale_factor or add_offset (the dataset then no longer loads). The form
// only has text boxes, so the type of every attribute is remembered here,
// before generateXMLfromForm overwrites datasetObj, and written back on save.
function attTypesOf(addAttributes) {
  const types = {};
  let atts = (addAttributes && addAttributes.att) || [];
  if (!Array.isArray(atts)) atts = [atts];
  atts.forEach(a => { if (a && a['@type']) types[a['@name']] = a['@type']; });
  return types;
}

function variableAttTypes(variables) {
  const bySourceName = {};
  let list = variables || [];
  if (!Array.isArray(list)) list = [list];
  list.forEach(v => {
    if (v && typeof v.sourceName === 'string') bySourceName[v.sourceName] = attTypesOf(v.addAttributes);
  });
  return bySourceName;
}

const ORIGINAL_ATT_TYPES = {
  global: attTypesOf(datasetObj.dataset.addAttributes),
  dataVariable: variableAttTypes(datasetObj.dataset.dataVariable),
  axisVariable: variableAttTypes(datasetObj.dataset.axisVariable),
};

// packing attributes must be numeric even when the type was already lost
// (files saved by the form before this fix)
const NUMERIC_ATT_DEFAULT_TYPES = { scale_factor: 'double', add_offset: 'double' };

function attForXML(name, value, types) {
  const att = { "@name": name };
  const type = (types && types[name]) || NUMERIC_ATT_DEFAULT_TYPES[name];
  if (type) att["@type"] = type;
  att["#"] = value;
  return { "att": att };
}

// Save errors are shown in a red box under the dataset title: the page is
// reloaded only when the server actually saved, so nothing typed is lost.
function showSaveError(message) {
  let box = document.getElementById('save_error');
  if (!box) {
    box = document.createElement('div');
    box.id = 'save_error';
    box.className = 'alert alert-danger small mx-2 mb-3';
    const titleRow = document.getElementById('dataset_title')?.closest('.row');
    if (titleRow) titleRow.after(box); else document.body.prepend(box);
  }
  box.textContent = message;
  box.scrollIntoView({ block: 'center', behavior: 'smooth' });
}

async function postSave(id, text, onSaved) {
  try {
    const response = await fetch(`${URL_PATH}/api/dataset/xml/save?id=${id}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: text })
    });
    if (!response.ok) {
      let detail = '';
      try {
        const json = await response.json();
        detail = json.error || json.message || '';
      } catch (e) {
        detail = '';
      }
      showSaveError(`Not saved: ${detail || 'the server refused the changes (error ' + response.status + ')'}.`);
      return;
    }
    // saved, possibly with a note (e.g. metadata_link, see api.py's save())
    try {
      const json = await response.clone().json();
      if (json && json.warning) window.alert(`Saved. ${json.warning}`);
    } catch (e) { /* plain "ok" */ }
    onSaved();
  } catch (e) {
    showSaveError('Not saved: the server could not be reached.');
  }
}

// name of a field the form refuses, for the "Not saved" message: a field of
// a variable card (dataType, units...) also says which variable it belongs to
function invalidFieldLabel(el) {
  const name = el.name || el.id;
  return el.closest('.card[id^="collapsible_"]') ? `${name} of variable "${variableNameOf(el)}"` : name;
}

function save(id) {

  var tabEl = document.querySelector('button[data-bs-toggle="tab"].active');

  // tabEl is null in user view.
  if(tabEl == null || tabEl.id == 'nav-form-tab') {
    // check form validity
    var form = document.getElementById("datasetForm");
    if (!validateContributors()) {
      showSaveError('Not saved: add at least one contributor.');
      return;
    }
    if (form.checkValidity() === false){
        // some fields (e.g. a contributor's institution, hidden behind its
        // TomSelect widget) cannot show the browser's own message: list them
        // (only fields of this form: "New attribute name" belongs to another)
        const problems = [...form.querySelectorAll(':invalid')]
          .filter(el => el.form === form && el.validationMessage)
          .map(el => `${invalidFieldLabel(el)}: ${el.validationMessage}`);
        showSaveError(`Not saved: ${[...new Set(problems)].join(' ')}`);
        return;
    }
    let xml = generateXMLfromForm();

    postSave(id, xml, () => {
      original_xml = xml;
      location.reload(true);
    });
  }

  if(tabEl != null && tabEl.id == 'nav-xml-tab') {
    postSave(id, myCodeMirror.getValue(), () => {
      location.reload(true);
    });
  }
}

function check_pending_changes() {
  if (original_xml != generateXMLfromForm()){
    alert("There are unsaved changes, save or discard the changes before continuing");
    return true;
  }
  return false;
}

function validate(id) {
  if (check_pending_changes()){
    return
  }

  var myModal = new bootstrap.Modal(document.getElementById('staticBackdrop'));
  myModal.show();

  var spinner = document.getElementById("spinner");
  var modalRelevant = document.getElementById("modal-relevant");
  var modalText = document.getElementById("modal-text");
  var modalAccordion = document.getElementById("logsAccordion");
  modalRelevant.innerText = "";
  modalText.innerText = "";
  modalAccordion.classList.add("visually-hidden");

  fetch(`${URL_PATH}/api/dataset/xml/validate?id=${id}`)
  .then(response => response.json())
  .then(data => {
    spinner.classList.add("visually-hidden");
    if (data.successfully) {
      renderValidationSuccess(modalRelevant);
    } else if (data.error_summary) {
      renderValidationErrorSummary(modalRelevant, data.error_summary);
    } else {
      modalRelevant.innerText = data.relevant_error;
    }
    modalText.innerText = data.output;
    modalAccordion.classList.remove("visually-hidden");
  });
}

function renderValidationSuccess(container) {
  var box = document.createElement("div");
  box.className = "alert alert-success mb-3";

  var title = document.createElement("div");
  title.className = "fw-bold mb-1";
  title.innerHTML = '<i class="bi bi-check-circle-fill"></i> ';
  title.appendChild(document.createTextNode("The dataset is valid"));
  box.appendChild(title);

  // the template words the next step for the user's role and the dataset's state
  var text = document.createElement("div");
  text.innerHTML = document.getElementById("validation-next-step").innerHTML;
  box.appendChild(text);
  container.appendChild(box);
}

function renderValidationErrorSummary(container, summary) {
  var box = document.createElement("div");
  box.className = "alert alert-danger mb-2";

  if (summary.title) {
    var title = document.createElement("div");
    title.className = "fw-bold mb-1";
    title.innerText = summary.title;
    box.appendChild(title);
  }

  var line = document.createElement("div");
  line.className = "font-monospace small text-break";
  line.innerText = summary.line;
  box.appendChild(line);
  container.appendChild(box);

  if (summary.hint) {
    var hint = document.createElement("div");
    hint.className = "text-muted mb-3";
    hint.innerText = summary.hint;
    container.appendChild(hint);
  }
}

function reload(button,id) {
  if (check_pending_changes()){
    return
  }

  // disable button until dataset is published or reloaded
  button.disabled = true;
  
  document.getElementById('action-button-spinner').classList.remove('hide');
  document.getElementById('action-button-text').classList.add('hide');

  fetch(`${URL_PATH}/api/dataset/reload?id=${id}`)
  .then(response => response.json())
  .then(data => {
    document.getElementById('action-button-spinner').classList.add('hide');
    document.getElementById('action-button-text').classList.remove('hide');
    if (data.requested) {
      // dataset is still disabled and only an admin can enable it - nothing
      // to reload, an email was sent instead (see api.py's reload()). The
      // button keeps reading "Reload" either way; keep it disabled so a
      // non-admin can't spam the request, and explain what happened via the
      // modal below instead of changing the button's own label.
      if (data.already_requested) {
        showMessageModal("Already requested", "An admin was already notified and hasn't enabled this dataset yet.");
      } else {
        showMessageModal("Request sent", "An admin has been notified to enable and publish this dataset. The dataset's creator_email will get an email once it's enabled.");
      }
      return;
    }
    button.disabled = false;
    location.reload(true);
  });
}

function closeValidateModal(){
  var spinner = document.getElementById("spinner");
  var modalText = document.getElementById("modal-text");

  spinner.classList.remove("visually-hidden");
  modalText.innerText = "";
  location.reload(true);
}

// returns an Object where each key-value pairs are the common attribute and an array of the elements which have the attribute.
function groupElementsByCommonAttribute(elements, attribute) {
 
  const groupedElements = {};

  elements.forEach(el => {
    if(el.hasAttribute(attribute)) {
      const attr = el.getAttribute(attribute);

      // check if an array for this attribute value already exists
      if(!groupedElements[attr]) {
        groupedElements[attr] = [];
      }

      groupedElements[attr].push(el)
    }
  });

  return groupedElements;
}


function getDataVariablesForXML(dataVariables) { //dataVariables is an object

  let newDataVariables = {};
  
  Object.keys(dataVariables).forEach(key => {
    
    let tempArray = dataVariables[key];
    let tempObject = {};

    tempArray.forEach(x => {
      tempObject[x.name] = x.value;
    });

    newDataVariables[key] = tempObject;
  });

  return newDataVariables;
}


// typesBySourceName: ORIGINAL_ATT_TYPES.dataVariable or .axisVariable;
// variables: the form's variables (same keys), to find each one's sourceName
function getDataVarAttrObjectForXML(dataVarAttributes, typesBySourceName, variables) { //dataVarAttributes is an object
  let newDataVarAttributes = {};

  Object.keys(dataVarAttributes).forEach(key => {
    
    let tempArray = dataVarAttributes[key];
    const sourceName = variables && variables[key] ? variables[key].sourceName : undefined;
    const types = (typesBySourceName && typesBySourceName[sourceName]) || {};
    //skip empty field before save
    tempArray = tempArray.filter(x =>  x.value !== "").map(x => attForXML(x.name, x.value, types));
    let tempObject = { '#' : tempArray }

    newDataVarAttributes[key] = tempObject;
  });

  return newDataVarAttributes;
}

// datasetObj comes from xmltodict (api/edit.html), which keeps an element's
// text next to its attributes under "#text"; toXML() expects "#" and would
// write "#text" out as an element (<#text>...</#text>: broken XML), e.g. for
// <connectionProperty name="user">...</connectionProperty>.
function datasetToXML(data) {
  const convert = value => {
    if (Array.isArray(value)) return value.map(convert);
    if (value === null || typeof value !== 'object') return value;
    const out = {};
    for (const [key, item] of Object.entries(value)) out[key === '#text' ? '#' : key] = convert(item);
    return out;
  };
  return toXML(convert(data), null, 2);
}

function generateXMLfromForm() {

  let globalInputs = document.querySelectorAll("[id^='global_']:is(input, select):not(.deleted_field)")
  let dataVarInputs = document.querySelectorAll("[id^='var_']:not(.deleted_field)");
  let dataVarAttributesInputs = document.querySelectorAll("[id^='varattr_']:not(.deleted_field)");

  let axisVarInputs = document.querySelectorAll("[id^='axis_var_']:not(.deleted_field)");
  let dataxisVarAttributesInputs = document.querySelectorAll("[id^='axis_varattr_']:not(.deleted_field)");

  // the contributors table writes the four contributor_* hidden inputs
  syncContributorInputs();

  // get JSobject version of the dataset xml file and updated the values with the form
  let data = datasetObj;

  if(data.dataset['@type'].includes("FromErddap")) {
    data.dataset.sourceUrl = document.getElementById('global_sourceUrl').value;
    const datasetXML = datasetToXML(data);
    return datasetXML;
  }
  
  data.dataset.addAttributes = { "#": [] };
  data.dataset.dataVariable = [];
  data.dataset.axisVariable = [];

  // default roles used when the "Accessible to" field is left empty (it's
  // admin-only - see edit.html - so this is always what a non-admin gets):
  // a role unique to this dataset (so one person's access doesn't leak into
  // every other private dataset) plus the standing ADMIN role that can
  // always see every private dataset. An admin still has to assign the
  // per-dataset role (or ADMIN) to an ERDDAP user for it to grant access.
  const DEFAULT_PRIVATE_ROLES = `PRIVATE_${data.dataset['@datasetID']},ADMIN`;

  const privateSwitch = document.getElementById('privateDatasetSwitch');
  if (privateSwitch && privateSwitch.checked) {
    const rolesInput = document.getElementById('accessibleTo');
    const roles = rolesInput ? rolesInput.value.trim() : '';
    data.dataset.accessibleTo = roles || DEFAULT_PRIVATE_ROLES;

    // default: graphs/metadata stay public, only the raw data requires login
    // (matches how private datasets are normally set up - see IADC's own
    // datasets, e.g. graphsAccessibleTo=public alongside accessibleTo).
    // Admins can still opt out via the checkbox to lock down everything.
    const graphsCheckbox = document.getElementById('graphsAccessibleTo');
    if (graphsCheckbox && !graphsCheckbox.checked) {
      delete data.dataset.graphsAccessibleTo;
    } else {
      data.dataset.graphsAccessibleTo = "public";
    }
  } else {
    delete data.dataset.accessibleTo;
    delete data.dataset.graphsAccessibleTo;
  }

  // note the restriction in the ACDD "license" global attribute too (the
  // conventional NC_GLOBAL attribute for access/distribution constraints -
  // there's no separate standard attribute for this), so it's visible to
  // anyone reading the dataset's own metadata, not just via ERDDAP's
  // accessibleTo mechanism. Strip it first so toggling private on/off
  // repeatedly doesn't pile up duplicate notes.
  const LICENSE_EMBARGO_NOTE = " | Data access restricted (embargo) - contact the point of contact to request access.";
  // The note goes only into the XML: the license field itself keeps the bare
  // license (edit/field.html strips the note when the page opens), otherwise
  // it would show up in the free-text license box.
  const licenseInput = document.getElementById('global_license');
  let licenseForXML = null;
  if (licenseInput) {
    let license = licenseInput.value;
    if (license.endsWith(LICENSE_EMBARGO_NOTE)) {
      license = license.slice(0, -LICENSE_EMBARGO_NOTE.length);
      licenseInput.value = license;
    }
    licenseForXML = (privateSwitch && privateSwitch.checked) ? license + LICENSE_EMBARGO_NOTE : license;
  }

  const dataVariables = groupElementsByCommonAttribute(dataVarInputs, 'data-varnum');
  const dataVarAttributes = groupElementsByCommonAttribute(dataVarAttributesInputs, 'data-varnum');

  const axisVariables = groupElementsByCommonAttribute(axisVarInputs, 'data-varnum');
  const axisVarAttributes = groupElementsByCommonAttribute(dataxisVarAttributesInputs, 'data-varnum');

  const newDataVariables = getDataVariablesForXML(dataVariables);
  const newDataVarAttributes = getDataVarAttrObjectForXML(dataVarAttributes, ORIGINAL_ATT_TYPES.dataVariable, newDataVariables);

  const newAxisVariables = getDataVariablesForXML(axisVariables);
  const newAxisVarAttributes = getDataVarAttrObjectForXML(axisVarAttributes, ORIGINAL_ATT_TYPES.axisVariable, newAxisVariables);

  // keywords picked from the GCMD list: declare the vocabulary (ACDD
  // keywords_vocabulary) so ERDDAP and GeoNetwork know what they are
  const keywordsSelect = document.getElementById('global_keywords');
  let keywordsVocabulary = document.getElementById('global_keywords_vocabulary');
  if (keywordsSelect && keywordsSelect.multiple && !keywordsSelect.classList.contains('deleted_field')) {
    // everything in this field is a GCMD keyword (free words go in "Other keywords")
    const hasGcmd = keywordsSelect.selectedOptions.length > 0;
    if (hasGcmd && !keywordsVocabulary) {
      data.dataset.addAttributes['#'].push({
        "att": { "@name": "keywords_vocabulary", "#": "GCMD Science Keywords" }
      });
    } else if (hasGcmd && !keywordsVocabulary.value.trim()) {
      // only when empty: a dataset may declare several vocabularies (EMSO:
      // "GCMD Science Keywords, Observatories of the Seas Ontology, ..."),
      // paired by position with keywords_vocabulary_uri - never overwrite them
      keywordsVocabulary.value = "GCMD Science Keywords";
    }
  }

  // the "Other keywords" field is saved in the same ACDD `keywords`
  // attribute as the GCMD ones (ERDDAP has only one)
  const otherKeywords = document.getElementById('keywords_other');
  const otherKeywordValues = otherKeywords
    ? Array.from(otherKeywords.selectedOptions).map(option => option.value)
    : [];

  globalInputs.forEach(el => {
    // global attributes
    let values = el.multiple
      ? Array.from(el.selectedOptions).map(option => option.value)
      : null;
    if (el.id === 'global_keywords') {
      values = values.concat(otherKeywordValues);
      // EMSO: keywords are paired by position with keywords_uri (and
      // keywords_type): keep the saved order, new keywords at the end
      const uris = document.getElementById('global_keywords_uri');
      if (uris && uris.value.trim() && el.dataset.original) {
        const original = el.dataset.original.split(',').map(k => k.trim()).filter(Boolean);
        const chosen = new Set(values);
        values = original.filter(k => chosen.has(k))
          .concat(values.filter(k => !original.includes(k)));
      }
    }
    const value = values
      ? values.join(el.dataset.join || ";")
      : (el === licenseInput ? licenseForXML : el.value);
    if (value != "") {
  
      const globalAttr = attForXML(el.name, value, ORIGINAL_ATT_TYPES.global);
  
      data.dataset.addAttributes['#'].push(globalAttr);
    }
  });

  // compose the final newDataVariables JS object for XML transformation
  Object.keys(newDataVariables).forEach(key => {
    newDataVariables[key]['addAttributes'] = newDataVarAttributes[key];
  });

  // push everything into the data.dataVariable array
  Object.keys(newDataVariables).forEach(key => {
    data.dataset.dataVariable.push(newDataVariables[key]);
  });

  // compose the final newAxisVariables JS object for XML transformation
  Object.keys(newAxisVariables).forEach(key => {
    newAxisVariables[key]['addAttributes'] = newAxisVarAttributes[key];
  });

  // push everything into the data.axisVariable array
  Object.keys(newAxisVariables).forEach(key => {
    data.dataset.axisVariable.push(newAxisVariables[key]);
  });

  const datasetXML = datasetToXML(data);

  return datasetXML;
}


// standard_name is optional: it is kept only if it is a name of the CF
// Standard Name Table (datalist standard_name_Options, see edit/form.html),
// otherwise the field is emptied and a note says what was removed. The
// units are never changed here (the data may be in degree_C even if the
// canonical unit is K); they are only suggested when the field is empty.
function normalizeStandardName(value) {
  return value.trim().toLowerCase().replace(/[\s-]+/g, '_');
}

function standardNameNote(el, text) {
  // red: the value is removed (units warnings are yellow: the unit stays)
  const group = document.getElementById(el.id + '_group');
  let note = document.getElementById(el.id + '_note');
  if (!text) { if (note) note.remove(); return; }
  if (!note) {
    note = document.createElement('div');
    note.id = el.id + '_note';
    note.className = 'alert alert-danger small py-1 px-2 mt-1 mb-0';
    group.appendChild(note);
  }
  note.textContent = '\u26A0 ' + text;
}

function checkStandardName(el, rowID, fillUnits) {
  const options = document.getElementById('standard_name_Options').options;
  const original = el.value;
  // "null" = ERDDAP ignores the data file's own standard_name: shown empty,
  // the server writes it back on save (see utils.clean_standard_names)
  if (original.trim() === '' || original.trim() === 'null') { el.value = ''; standardNameNote(el, ''); return; }
  const name = options.namedItem(original) ? original : normalizeStandardName(original);
  if (options.namedItem(name)) {
    el.value = name;
    standardNameNote(el, '');
    const prefix = el.id.startsWith("axis_varattr_") ? "axis_varattr_" : "varattr_";
    const units = document.getElementById(prefix + rowID + "units");
    if (fillUnits && units && units.value.trim() === '') {
      units.value = options.namedItem(name).getAttribute('data-name');
      add_field(units.id);
    }
  } else {
    el.value = '';
    standardNameNote(el, `"${original}" removed: it is not a CF standard name (choose one from the list or leave it empty).`);
  }
}

// Private datasets: show under the license what is actually saved (the
// license plus the embargo note, see generateXMLfromForm), without putting
// the note in the license field itself.
const EMBARGO_NOTE_PREVIEW = " | Data access restricted (embargo) - contact the point of contact to request access.";

function updateLicensePreview() {
  const preview = document.getElementById('license_saved_preview');
  const licenseInput = document.getElementById('global_license');
  const privateSwitch = document.getElementById('privateDatasetSwitch');
  if (!preview || !licenseInput) return;
  if (!(privateSwitch && privateSwitch.checked)) {
    preview.classList.add('d-none');
    return;
  }
  let license = licenseInput.value;
  if (license.endsWith(EMBARGO_NOTE_PREVIEW)) license = license.slice(0, -EMBARGO_NOTE_PREVIEW.length);
  preview.textContent = '\u{1F512} Saved as: ' + license + EMBARGO_NOTE_PREVIEW;
  preview.classList.remove('d-none');
}

document.addEventListener("DOMContentLoaded", function() {
  updateLicensePreview();
  document.getElementById('privateDatasetSwitch')?.addEventListener('change', updateLicensePreview);
  const licenseInput = document.getElementById('global_license');
  licenseInput?.addEventListener('input', updateLicensePreview);
  // the select's inline onchange copies the chosen code into the input first
  licenseInput?.closest('.input-group')?.querySelector('select')?.addEventListener('change', updateLicensePreview);
});

function resetIfInvalid(el, rowID) {
  checkStandardName(el, rowID, true);
}

// ---- units: checked with UDUNITS on the server (api/units/check) --------
// Warnings only: a unit is never emptied or rewritten unless the user clicks
// the proposed fix.
function variableNameOf(el) {
  // variable cards are titled "#N - destinationName"
  const title = el.closest('.card[id^="collapsible_"]')?.querySelector('h6')?.textContent || '';
  return title.split(' - ').slice(1).join(' - ').trim() || '?';
}

function unitsFields() {
  return [...document.querySelectorAll("[id^='varattr_'][name='units'], [id^='axis_varattr_'][name='units']")];
}

function standardNameFor(unitsEl) {
  const sn = document.getElementById(unitsEl.id.replace(/units$/, 'standard_name'));
  return sn ? sn.value : '';
}

function unitsNote(el, result) {
  const id = el.id + '_unitsnote';
  document.getElementById(id)?.remove();
  if (!result) return;
  // a warning to check, same pale yellow as the summary under "Variables":
  // the unit itself is never changed
  const note = document.createElement('div');
  note.id = id;
  note.className = 'alert alert-warning small py-1 px-2 mt-1 mb-0';
  note.textContent = '\u26A0 ' + result.message + ' ';
  if (result.suggestion) {
    const fix = document.createElement('a');
    fix.href = '#';
    fix.textContent = `Use "${result.suggestion}"`;
    fix.addEventListener('click', event => {
      event.preventDefault();
      el.value = result.suggestion;
      checkUnits([el]);
    });
    note.appendChild(fix);
  }
  document.getElementById(el.id + '_group')?.appendChild(note);
}

async function checkUnits(fields) {
  if (!fields.length) return [];
  try {
    const response = await fetch(`${URL_PATH}/api/units/check`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items: fields.map(el => ({ units: el.value, standard_name: standardNameFor(el) })) })
    });
    const results = await response.json();
    fields.forEach((el, i) => unitsNote(el, results[i]));
    return results;
  } catch (e) {
    return [];
  }
}

document.addEventListener("DOMContentLoaded", async function() {
  const fields = unitsFields();
  const results = await checkUnits(fields);
  const wrong = fields.map((el, i) => results[i] ? `${variableNameOf(el)} ("${el.value}")` : null).filter(Boolean);
  if (wrong.length) {
    addVariableIssues('units', `${wrong.length} unit(s) to check`, 'alert-warning',
      `Units that look wrong (checked with UDUNITS, the unit library CF uses): ${wrong.join(', ')}. ` +
      `Open each variable to see why and the proposed fix; nothing is changed unless you apply it.`);
  }
  // re-check a variable when its units or standard_name change
  document.addEventListener('change', event => {
    const el = event.target;
    if (!el.id) return;
    if (el.name === 'units') checkUnits([el]);
    if (el.name === 'standard_name') {
      const units = document.getElementById(el.id.replace(/standard_name$/, 'units'));
      if (units) checkUnits([units]);
    }
  });
});

// Problems found on the variables, in one collapsed card under "Variables"
// (div#variables_issues in edit/form.html): a red section for standard
// names (removed) and a yellow one for units (only to check).
const variableIssues = {};

function addVariableIssues(kind, summary, cssClass, text) {
  const host = document.getElementById('variables_issues');
  if (!host) return;
  let card = document.getElementById('variables_issues_card');
  if (!card) {
    card = document.createElement('div');
    card.id = 'variables_issues_card';
    card.className = 'card mb-3';
    card.innerHTML =
      '<button type="button" class="card-header btn text-start small fw-bold" data-bs-toggle="collapse" ' +
      'data-bs-target="#variables_issues_body" aria-expanded="false" aria-controls="variables_issues_body">' +
      '<span id="variables_issues_title"></span> <span class="fw-normal text-muted">(click to see)</span></button>' +
      '<div id="variables_issues_body" class="collapse"><div class="card-body pb-1"></div></div>';
    host.appendChild(card);
  }
  const section = document.createElement('div');
  section.className = `alert ${cssClass} small`;
  section.textContent = text;
  card.querySelector('.card-body').appendChild(section);
  variableIssues[kind] = summary;
  document.getElementById('variables_issues_title').textContent =
    '\u26A0 ' + Object.values(variableIssues).join(', ');
}

// values already in the dataset: same rule, applied when the page opens
document.addEventListener("DOMContentLoaded", function() {
  const removed = [];
  document.querySelectorAll("input[list='standard_name_Options']").forEach(el => {
    const before = el.value.trim();
    checkStandardName(el, el.dataset.varnum, false);
    if (before !== '' && before !== 'null' && el.value === '') {
      // variable cards are collapsed: name the variable in a notice on top
      // card title is "#N - destinationName"
      const title = el.closest('.card[id^="collapsible_"]')?.querySelector('h6')?.textContent || '';
      const variable = title.split(' - ').slice(1).join(' - ').trim() || '?';
      removed.push(`${variable} ("${before}")`);
    }
  });
  if (removed.length) {
    addVariableIssues('standard_name', `${removed.length} standard name(s) removed`, 'alert-danger',
      `Not CF standard names, emptied and removed when you save: ${removed.join(', ')}. ` +
      `The attribute is optional: pick a name from the list if one fits.`);
  }
});

document.addEventListener("DOMContentLoaded", function() {
  original_xml = generateXMLfromForm();
});

window.onbeforeunload = function(){
  if (original_xml != generateXMLfromForm()){
    return 'There are unsaved changes, are you sure you want to leave?';
  }
};

function delete_field(field){
  document.getElementById(field+"_label").classList.add("deleted_field");
  document.getElementById(field).classList.add("deleted_field");
  document.getElementById(field).disabled = true;
  document.getElementById(field+"_delete").classList.add("d-none");
  document.getElementById(field+"_add").classList.remove("d-none");
}

function add_field(field){
  document.getElementById(field+"_label").classList.remove("deleted_field");
  document.getElementById(field).classList.remove("deleted_field");
  document.getElementById(field).disabled = false;
  document.getElementById(field+"_add").classList.add("d-none");
  document.getElementById(field+"_delete").classList.remove("d-none");
}

function add_custom_field(event){
  var form = document.getElementById("add_custom_field");
  if (form.checkValidity() === false){
      form.reportValidity();   
      return; 
  }
  var name = document.getElementById("add_custom_field_name").value;
  template = document.getElementById("global_field_template");
  let clone = document.createElement('span');
  clone.innerHTML = template.innerHTML.replaceAll("empty", name);
  template.before(clone);
  document.getElementById("add_custom_field_name").value = ""
  return false;
}

function enableDataset(input, id) {
  let data = datasetObj;
  
  data.dataset['@active'] = input.checked;

  const xml = datasetToXML(data);

  postSave(id, xml, () => {
    original_xml = xml;
    location.reload(true);
  });
}

function generateOpendapUrl(id, link) {
  // get the ERDDAP netcdf file
  nc_url = `${link}.nc`

  let anchor = document.getElementById('nc_url');
  let spinner = new Spinner(document.getElementById('nc_url_spinner'));
  
  // prepare UI
  spinner.show();
  anchor.href = null;
  anchor.innerHTML = null;

  // download it on the server
  fetch(`${URL_PATH}/api/dataset/downloadnc`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json'
    },
    body: JSON.stringify({ 'id' : id ,
                           'link' : nc_url })
  })
  .then(response => response.json())
  .then(data => {
    spinner.hide();
    anchor.href = data.link;
    anchor.innerHTML = data.link;
  });
}



// tooltips
setTooltipMessage('cdm_data_type', 
  "cdm_data_type (from the <a href='https://wiki.esipfed.org/Attribute_Convention_for_Data_Discovery_1-3' target='_blank'>ACDD metadata standard</a>) is a global attribute that indicates the Unidata Common Data Model data type for the dataset.");

setTooltipMessage('Conventions',
  "Conventions is a comma-separated list of metadata standards that this dataset follows.",);

setTooltipMessage('creator_name',
  "creator_name (from the ACDD metadata standard) is the recommended way to identify the person, organization, or project (if not a specific person or organization), most responsible for the creation (or most recent reprocessing) of this data.");

setTooltipMessage('creator_url',
  "creator_url (from the ACDD metadata standard) is the recommended way to identify a URL for organization that created the dataset, or a URL with the creator's information about this dataset.");

setTooltipMessage('infoUrl',
  "infoUrl is a <b>required</b> global attribute with the URL of a web page with more information about this dataset (usually at the source institution's website).");

setTooltipMessage('institution',
  "institution (from the CF and ACDD metadata standards) is a <b>required</b> global attribute with the short version of the name of the institution which is the source of this data (usually an acronym, usually <20 characters).");

setTooltipMessage('keywords',
  "keywords (from the ACDD metadata standard) is a recommended comma-separated list of words and short phrases (for example, GCMD Science Keywords) that describe the dataset in a general way, and not assuming any other knowledge of the dataset (for example, for oceanographic data, include ocean).");

setTooltipMessage('summary',
  'summary (from the CF and ACDD metadata standards) is a <b>required</b> global attribute with a long description of the dataset (usually < 500 characters). Summary is very important because it allows clients to read a description of the dataset that has more information than the title and thus quickly understand what the dataset is.');

setTooltipMessage('title',
  'title (from the CF and ACDD metadata standards) is a <b>required</b> global attribute with the short description of the dataset (usually <=95 characters).');

setTooltipMessage('creator_email',
  'creator_email (from the ACDD metadata standard) is the <b>required</b> way to identify an email address (correctly formatted) that provides a way to contact the creator.');

setTooltipMessage('publisher_name',
"publisher_name (from the ACDD metadata standard) is the <b>required</b> way to identify the person, organization, or project which is publishing this dataset. Compared to creator_name, the publisher probably didn't significantly modify or reprocess the data; the publisher is just making the data available in a new venue.");

setTooltipMessage('publisher_email',
'publisher_email (from the ACDD metadata standard) is the <b>required</b> way to identify an email address (correctly formatted) that provides a way to contact the publisher.');

setTooltipMessage('publisher_institution',
'publisher_institution (from the ACDD metadata standard) is a <b>required</b> global attribute with the short version of the name of the publisher institution (usually an acronym, usually <20 characters).');

setTooltipMessage('history',
'history (from the ACDD metadata standard) is a <b>required</b> multi-line String global attribute with a line for every processing step that the data has undergone. Ideally, each line has an ISO 8601:2004(E) formatted date+timeZ (for example, 2011-08-05T08:55:02Z) followed by a description of the processing step.');

setTooltipMessage('license',
'license (from the ACDD metadata standard) is <b>required</b> global attribute with the license and/or usage restrictions.');

setTooltipMessage('creator_type',
  "creator_type (from the ACDD metadata standard) says what creator_name is: <b>person</b> (a named individual), <b>institution</b> (an organisation), <b>group</b> (a team or project) or <b>position</b> (a role, such as Data manager). An institution or group is exported to GeoNetwork and DataCite as an organisation, not as a person.");

setTooltipMessage('cdm_timeseries_variables',
"cdm_timeseries_variables is <b>required</b> a comma-separated list generated by ERDDAP depending on the cdm_data_type, containing variables describing dataset features.");

// EMSO and other datasets with keywords_uri: each keyword is paired by
// position with a URI (keywords_uri) and a type (keywords_type), so removing
// or adding one here would shift all the pairs after it. The two keyword
// fields are read-only; the three lists are edited together in the XML tab.
// (common.js builds the pickers in its own ready handler, which runs first.)
$(document).ready(() => {
  const uris = document.getElementById('global_keywords_uri');
  const group = document.getElementById('global_keywords_group');
  if (!uris || !uris.value.trim() || !group) return;
  ['global_keywords', 'keywords_other'].forEach(id => {
    const el = document.getElementById(id);
    if (el && el.tomselect) el.tomselect.lock();
  });
  ['keywords_other_clear', 'gcmd_suggestions', 'global_keywords_delete'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.classList.add('d-none');
  });
  group.classList.add('keywords-locked');
  const note = document.createElement('div');
  note.id = 'keywords_locked_note';
  note.className = 'w-100 mt-1 small text-muted';
  note.innerHTML = '<i class="bi bi-lock"></i> These keywords are paired one by one with '
    + '<b>keywords_uri</b> and <b>keywords_type</b>, so they cannot be changed here. '
    + 'To change them, edit keywords, keywords_uri and keywords_type together in the <b>XML</b> tab.';
  const label = document.getElementById('global_keywords_label');
  if (label && label.nextSibling) label.parentNode.insertBefore(note, label.nextSibling);
  else group.prepend(note);
});

// ---- contributors table (edit/contributors.html) -------------------------
// One row per person: name, email, institution, role (ISO 19115
// CI_RoleCode). Saved as the parallel ";"-separated global attributes
// contributor_name, contributor_email, contributor_institution and
// contributor_role. A role that is not an ISO code (ISP's EMSO datasets have
// DataCite types, space-separated: "DataManager Supervisor Researcher") shows
// as author and is written back as it was, in the same format, unless the
// role of that row is changed.
const contributorsTable = (() => {
  const dataEl = document.getElementById('contributors_data');
  const tbody = document.getElementById('contributors_rows');
  if (!dataEl || !tbody) return null;

  const config = JSON.parse(dataEl.textContent);
  const ROLES = config.roles;                      // {code: explanation}
  const roleByLower = Object.fromEntries(Object.keys(ROLES).map(code => [code.toLowerCase(), code]));
  const isoRole = value => roleByLower[(value || '').trim().toLowerCase()] || 'author';
  // the role menu: ISO codes, or the DataCite contributor types for EMSO
  // datasets (EMSO Metadata Specifications)
  const DATACITE = config.role_vocabulary === 'datacite';
  const MENU_ROLES = DATACITE ? config.datacite_roles : ROLES;
  const MENU_DEFAULT = DATACITE ? 'Researcher' : 'author';
  const menuByLower = Object.fromEntries(Object.keys(MENU_ROLES).map(code => [code.toLowerCase(), code]));
  const menuRole = value => menuByLower[(value || '').trim().toLowerCase()] || MENU_DEFAULT;
  const fold = text => (text || '').normalize('NFKD').replace(/[̀-ͯ]/g, '')
    .toLowerCase().replace(/\s+/g, ' ').trim();
  const EMAIL_RE = /^[^\s@;,]+@[^\s@;,]+\.[^\s@;,]+$/;

  // ORCID iD, bare or as an orcid.org link -> "0000-0002-1825-0097"; ''
  // when empty, null when not valid (format or ISO 7064 MOD 11-2 check digit)
  function normalizeOrcid(value) {
    const v = (value || '').trim();
    if (!v) return '';
    const m = v.match(/^(?:https?:\/\/(?:www\.)?orcid\.org\/)?(\d{4})-?(\d{4})-?(\d{4})-?(\d{3}[\dXx])\/?$/);
    if (!m) return null;
    const digits = m.slice(1).join('').toUpperCase();
    let total = 0;
    for (const d of digits.slice(0, 15)) total = (total + Number(d)) * 2;
    const check = (12 - total % 11) % 11;
    if ((check === 10 ? 'X' : String(check)) !== digits[15]) return null;
    return m.slice(1).join('-').toUpperCase();
  }
  const ORCID_ERROR = 'Not a valid ORCID iD (16 digits, e.g. 0000-0002-1825-0097: check for a typo).';

  // ORCID input: shows a link to the profile when the iD is valid, and
  // rewrites a pasted orcid.org link as the bare iD
  // the ORCID iD icon (static/img/orcid-id.svg), linking to the profile
  function orcidIcon(id, size = 16) {
    const img = el('img', '', { src: `${URL_PATH}/img/orcid-id.svg`, alt: 'ORCID iD', width: size, height: size });
    if (!id) return img;
    const link = el('a', 'ms-1', { href: `https://orcid.org/${id}`, target: '_blank', rel: 'noopener',
                                   title: `ORCID iD ${id}: open the profile` });
    link.appendChild(img);
    return link;
  }

  function orcidInput(input) {
    const group = el('div', 'input-group input-group-sm flex-nowrap');
    // the iD icon in front of the field: a link to the profile once the iD
    // is valid, faded until then
    const link = el('a', 'input-group-text px-2', { target: '_blank', rel: 'noopener' });
    link.appendChild(orcidIcon(null));
    input.replaceWith(group);
    group.append(link, input);
    const update = () => {
      const id = normalizeOrcid(input.value);
      if (id) {
        link.href = `https://orcid.org/${id}`;
        link.title = 'Open the ORCID profile';
      } else {
        link.removeAttribute('href');
        link.title = 'ORCID iD (optional)';
      }
      link.style.opacity = id ? '1' : '0.4';
    };
    input.addEventListener('input', update);
    input.addEventListener('blur', () => {
      const id = normalizeOrcid(input.value);
      if (id) input.value = id;
      update();
    });
    update();
    return input;
  }

  // rows were added, removed or moved, or a role was changed: until then
  // contributor_role is saved exactly as it was
  let changed = false;
  const creatorOrcid = document.getElementById('contributors_creator_orcid');
  let dragged = null;

  function el(tag, className, attrs = {}) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
    return node;
  }

  function addRow(person = {}, focus = false) {
    const tr = el('tr', 'contributor-row');
    tr.dataset.rawRole = person.raw_role || '';

    // drag handle: the row is draggable only while the handle is held, so
    // selecting text in the inputs still works
    const handleCell = el('td', 'text-muted');
    const handle = el('span', 'contributor-handle', { title: 'Drag to change the order', role: 'button' });
    handle.style.cursor = 'grab';
    handle.innerHTML = '<i class="bi bi-grip-vertical fs-5"></i>';
    handle.addEventListener('mousedown', () => { tr.draggable = true; });
    handle.addEventListener('mouseup', () => { tr.draggable = false; });
    handleCell.appendChild(handle);

    const nameCell = el('td', 'position-relative');
    const name = el('input', 'form-control form-control-sm contributor-name',
      { type: 'text', name: 'contributor_row_name', placeholder: 'First name Last name', autocomplete: 'off', required: '' });
    name.value = person.name || '';
    // position: fixed (placed under the input when shown): the table's
    // scroll wrapper would cut an absolute list
    const suggestions = el('div', 'list-group position-fixed shadow d-none contributor-suggestions');
    suggestions.style.zIndex = 1050;
    suggestions.style.minWidth = '24rem';
    nameCell.append(name, suggestions);

    const emailCell = el('td');
    const email = el('input', 'form-control form-control-sm contributor-email',
      { type: 'email', name: 'contributor_row_email', placeholder: 'name@example.org', autocomplete: 'off', required: '' });
    email.value = person.email || '';
    emailCell.appendChild(email);

    const institutionCell = el('td', 'contributor-institution-cell');
    const institution = el('select', 'form-control p-0 m-0 contributor-institution',
      { name: 'contributor_row_institution', placeholder: 'Select an institute...', autocomplete: 'off', required: '' });
    if (person.institution) {
      const option = el('option', '', { value: person.institution, selected: '' });
      option.textContent = person.institution;
      institution.appendChild(option);
    }
    institutionCell.appendChild(institution);

    const orcidCell = el('td');
    const orcid = el('input', 'form-control form-control-sm contributor-orcid',
      { type: 'text', name: 'contributor_row_orcid', placeholder: '0000-0000-0000-0000', autocomplete: 'off' });
    orcid.value = person.orcid || '';
    orcidCell.appendChild(orcid);
    orcidInput(orcid);

    const roleCell = el('td');
    const role = el('select', 'form-select form-select-sm contributor-role', { name: 'contributor_row_role' });
    Object.entries(MENU_ROLES).forEach(([code, explanation]) => {
      const option = el('option', '', { value: code });
      // "Supervisor — supervisor" says nothing more: the code only
      option.textContent = explanation && explanation.toLowerCase() !== code.toLowerCase()
        ? `${code} — ${explanation}` : code;
      role.appendChild(option);
    });
    role.value = menuRole(person.raw_role);
    roleCell.appendChild(role);

    const deleteCell = el('td');
    const remove = el('button', 'btn btn-sm btn-link text-danger p-0', { type: 'button', title: 'Remove this contributor' });
    remove.innerHTML = '<i class="fa-solid fa-trash"></i>';
    deleteCell.appendChild(remove);

    // messages of the row, aligned with the fields (under Name … Role)
    const messages = el('tr', 'contributor-messages d-none');
    const messagesCell = el('td', 'pt-0 border-top-0', { colspan: '6' });
    messages.append(el('td', 'pt-0 border-top-0'), messagesCell);

    tr.append(handleCell, nameCell, emailCell, institutionCell, orcidCell, roleCell, deleteCell);
    tr._messages = messages;
    tbody.append(tr, messages);

    // dropdown in <body>: the table's scroll wrapper would cut it off
    const ts = initInstituteSelect(institution, { dropdownParent: 'body' });
    tr._fields = { name, email, institution, ts, orcid, role };
    tr._messagesCell = messagesCell;
    // the institution is cut to one line: full name in the tooltip
    const institutionTitle = () => { ts.wrapper.title = institution.value || ''; };
    institutionTitle();
    ts.on?.('change', institutionTitle);

    remove.addEventListener('click', () => {
      tr.remove(); messages.remove();
      changed = true;
      refresh();
    });
    role.addEventListener('change', () => {
      changed = true;
      refresh();
    });
    [name, email, orcid].forEach(input => input.addEventListener('input', refresh));
    institution.addEventListener('change', refresh);
    setupSuggestions(tr);

    if (focus) name.focus();
    return tr;
  }

  // ---- name suggestions: people in the other datasets of this CMS --------
  function setupSuggestions(tr) {
    const { name, email, ts, orcid } = tr._fields;
    const box = name.parentElement.querySelector('.contributor-suggestions');
    let timer = null, items = [], active = -1;

    function hide() { box.classList.add('d-none'); box.innerHTML = ''; items = []; active = -1; }

    function choose(person) {
      name.value = person.name;
      email.value = person.email;
      if (person.institution) {
        ts.addOption({ name: person.institution });
        ts.setValue(person.institution);
      }
      if (person.orcid && !orcid.value.trim()) {
        orcid.value = person.orcid;
        orcid.dispatchEvent(new Event('input'));
      }
      hide();
      refresh();
    }

    function show(people) {
      box.innerHTML = '';
      items = people;
      active = -1;
      if (!people.length) {
        // say it, otherwise the field looks broken
        const none = el('div', 'list-group-item py-1 small text-muted bg-light');
        none.textContent = 'Nobody with this name in the other datasets of this catalogue: type the name, email and institution.';
        box.appendChild(none);
        place();
        box.classList.remove('d-none');
        return;
      }
      people.forEach(person => {
        const item = el('button', 'list-group-item list-group-item-action py-1 small', { type: 'button' });
        const strong = el('span', 'fw-semibold');
        strong.textContent = person.name;
        const detail = el('span', 'text-muted');
        detail.textContent = ` · ${person.email || 'no email'}${person.institution ? ' · ' + person.institution : ''}${person.orcid ? ' · ORCID ' + person.orcid : ''}`;
        item.append(strong, detail);
        // mousedown: before the input's blur hides the list
        item.addEventListener('mousedown', event => { event.preventDefault(); choose(person); });
        box.appendChild(item);
      });
      const hint = el('div', 'list-group-item py-1 small text-muted bg-light');
      hint.textContent = 'From the other datasets of this catalogue: click to fill email and institution';
      box.appendChild(hint);
      place();
      box.classList.remove('d-none');
    }

    function place() {
      const r = name.getBoundingClientRect();
      box.style.top = `${r.bottom + 2}px`;
      box.style.left = `${r.left}px`;
    }

    function highlight(index) {
      const buttons = box.querySelectorAll('button');
      buttons.forEach((b, i) => b.classList.toggle('active', i === index));
      active = index;
    }

    name.addEventListener('input', () => {
      clearTimeout(timer);
      const q = name.value.trim();
      if (q.length < 3) { hide(); return; }
      timer = setTimeout(() => {
        fetch(`${URL_PATH}/api/contributors/suggest?q=${encodeURIComponent(q)}&exclude=${encodeURIComponent(datasetObj.dataset['@datasetID'] || '')}`)
          .then(response => response.ok ? response.json() : [])
          .then(people => {
            if (name.value.trim() !== q) return;   // typed on meanwhile
            // the exact person already in the row: nothing to suggest
            show(people.filter(p => !(fold(p.name) === fold(q) && p.email.toLowerCase() === email.value.trim().toLowerCase())));
          })
          .catch(() => hide());
      }, 200);
    });
    name.addEventListener('keydown', event => {
      if (!items.length) return;
      if (event.key === 'ArrowDown') { event.preventDefault(); highlight(Math.min(active + 1, items.length - 1)); }
      else if (event.key === 'ArrowUp') { event.preventDefault(); highlight(Math.max(active - 1, 0)); }
      else if (event.key === 'Enter' && active >= 0) { event.preventDefault(); choose(items[active]); }
      else if (event.key === 'Escape') hide();
    });
    name.addEventListener('blur', () => setTimeout(hide, 150));
    window.addEventListener('scroll', () => { if (!box.classList.contains('d-none')) place(); }, { passive: true });
  }

  // ---- drag to reorder ----------------------------------------------------
  tbody.addEventListener('dragstart', event => {
    dragged = event.target.closest('tr.contributor-row');
    if (!dragged) return;
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', '');
    dragged.classList.add('opacity-50');
  });
  tbody.addEventListener('dragover', event => {
    if (!dragged) return;
    event.preventDefault();
    const target = event.target.closest('tr.contributor-row');
    if (!target || target === dragged) return;
    const box = target.getBoundingClientRect();
    const before = event.clientY < box.top + box.height / 2;
    const anchor = before ? target : target._messages.nextSibling;
    tbody.insertBefore(dragged, anchor);
    tbody.insertBefore(dragged._messages, dragged.nextSibling);
  });
  tbody.addEventListener('dragend', () => {
    if (!dragged) return;
    dragged.classList.remove('opacity-50');
    dragged.draggable = false;
    dragged = null;
    changed = true;
    refresh();
  });

  function rows() {
    return [...tbody.querySelectorAll('tr.contributor-row')];
  }

  function creator() {
    const value = id => (document.getElementById(id)?.value || '').trim();
    // creator_type institution/group: creator_name is an organisation
    // (exported as organisationName only, an organizational DOI author)
    const type = value('global_creator_type').toLowerCase();
    return { name: value('global_creator_name'), email: value('global_creator_email'), institution: value('global_institution'),
             isOrg: type === 'institution' || type === 'group' };
  }

  // contributor_role entry of one row: the old value while the role is not
  // changed (an EMSO "DataManager" stays), else the ISO code
  function roleValue(tr) {
    const raw = tr.dataset.rawRole;
    const selected = tr._fields.role.value;
    return raw && menuRole(raw) === selected ? raw : selected;
  }

  // ---- inline checks ------------------------------------------------------
  function validate() {
    const seen = new Map();
    const owner = creator();
    rows().forEach((tr, index) => {
      const { name, email, institution, ts, orcid } = tr._fields;
      const errors = [], warnings = [];
      let nameNote = '';
      const n = name.value.trim(), e = email.value.trim();
      let nameError = '', emailError = '';
      if (!n) nameError = 'Name is required.';
      else if (/[,;]/.test(n)) nameError = 'One person per row: no commas in the name (add a row for each person).';
      else {
        const key = fold(n);
        const other = seen.get('n:' + key);
        if (other !== undefined) nameError = `Same person as row ${other + 1}.`;
        else seen.set('n:' + key, index);
        if (n === n.toLowerCase()) warnings.push('Check the capitals of the name (e.g. "Mario Rossi").');
        if (owner.name && key === fold(owner.name)) nameNote = 'Same person as the creator (first author, top row): kept in ERDDAP, listed only once in GeoNetwork and in the DOI.';
      }
      if (!e) emailError = 'Email is required.';
      else if (!EMAIL_RE.test(e)) emailError = 'Not a valid email address.';
      else {
        const other = seen.get('e:' + e.toLowerCase());
        if (other !== undefined && !nameError) emailError = `Same email as row ${other + 1}.`;
        else seen.set('e:' + e.toLowerCase(), index);
      }
      const institutionError = institution.value.trim() ? '' : 'Institution is required.';
      let orcidError = '';
      const id = normalizeOrcid(orcid.value);
      if (id === null) orcidError = ORCID_ERROR;
      else if (id) {
        const other = seen.get('o:' + id);
        if (other !== undefined && !nameError) orcidError = `Same ORCID as row ${other + 1}.`;
        else if (id === normalizeOrcid(creatorOrcid.value) && !(owner.name && fold(n) === fold(owner.name)))
          orcidError = 'Same ORCID as the creator.';
        else seen.set('o:' + id, index);
      }
      if (nameError) errors.push(nameError);
      if (emailError) errors.push(emailError);
      if (institutionError) errors.push(institutionError);
      if (orcidError) errors.push(orcidError);

      name.setCustomValidity(nameError ? `row ${index + 1}: ${nameError}` : '');
      email.setCustomValidity(emailError ? `row ${index + 1}: ${emailError}` : '');
      institution.setCustomValidity(institutionError ? `row ${index + 1}: ${institutionError}` : '');
      orcid.setCustomValidity(orcidError ? `row ${index + 1}: ${orcidError}` : '');
      ts.refreshValidityState?.(); ts.refreshState?.();   // TomSelect's own red "invalid" state
      // show red only once something was typed in the row (a new empty row
      // is not an error yet)
      const touched = n || e || institution.value || tr._shown;
      name.classList.toggle('is-invalid', !!(touched && nameError));
      email.classList.toggle('is-invalid', !!(touched && emailError));
      ts.wrapper.classList.toggle('is-invalid', !!(touched && institutionError));
      orcid.classList.toggle('is-invalid', !!orcidError);

      const cell = tr._messagesCell;
      cell.innerHTML = '';
      if (touched) {
        errors.forEach(text => { const d = el('div', 'small text-danger'); d.textContent = '✖ ' + text; cell.appendChild(d); });
      }
      warnings.forEach(text => { const d = el('div', 'small text-warning-emphasis'); d.textContent = '⚠ ' + text; cell.appendChild(d); });
      if (nameNote) { const d = el('div', 'contributor-name-note text-warning-emphasis'); d.textContent = '⚠ ' + nameNote; cell.appendChild(d); }
      // a role that is not an ISO code (EMSO: DataCite types), kept as written
      // while the role of the row is not changed
      const raw = tr.dataset.rawRole;
      if (raw && !menuByLower[raw.toLowerCase()] && roleValue(tr) === raw) {
        const d = el('div', 'contributor-name-note text-muted');
        d.textContent = `Role saved as "${raw}" (not an ISO role, counts as author in GeoNetwork and in the DOI).`;
        cell.appendChild(d);
      }
      tr._messages.classList.toggle('d-none', !cell.childNodes.length);
      // no line between the row and its messages
      tr.classList.toggle('has-messages', !!cell.childNodes.length);
    });
    const none = document.getElementById('contributors_none');
    none.classList.toggle('d-none', rows().length > 0);

    // the creator's ORCID (edited in the creator row)
    const creatorError = !owner.isOrg && normalizeOrcid(creatorOrcid.value) === null ? ORCID_ERROR : '';
    creatorOrcid.setCustomValidity(creatorError ? `creator: ${creatorError}` : '');
    creatorOrcid.classList.toggle('is-invalid', !!creatorError);
    const creatorMessages = document.getElementById('contributors_creator_messages');
    creatorMessages.firstElementChild.textContent = creatorError ? '✖ ' + creatorError : '';
    creatorMessages.firstElementChild.className = 'pt-0 border-top-0 small text-danger';
    creatorMessages.classList.toggle('d-none', !creatorError);

    // card header: how many people, and how many rows to fix
    const count = rows().length;
    const toFix = rows().filter(tr =>
      [tr._fields.name, tr._fields.email, tr._fields.institution, tr._fields.orcid].some(f => f.validationMessage)).length
      + (creatorError ? 1 : 0);
    document.getElementById('contributors_summary').textContent =
      count ? `${count} ${count === 1 ? 'person' : 'people'}` : 'none yet';
    const status = document.getElementById('contributors_status');
    status.className = 'badge ' + (toFix || !count ? 'text-bg-danger' : 'd-none');
    status.textContent = !count ? 'add at least one' : `${toFix} to fix`;
    return count > 0 && toFix === 0;
  }

  function open() {
    bootstrap.Collapse.getOrCreateInstance(document.getElementById('contributors_body'), { toggle: false }).show();
  }

  // ---- DOI preview: citation, DataCite creators and contributors --------
  // (as GeoNetwork's crosswalk lists them when a DOI is requested there)
  function showCreator() {
    const owner = creator();
    const show = (id, text) => {
      const box = document.getElementById(id);
      box.textContent = text || '';
      box.title = text || '';
    };
    show('contributors_creator_name', owner.name || '(creator_name is empty)');
    show('contributors_creator_email', owner.email);
    show('contributors_creator_institution', owner.institution);
    document.getElementById('contributors_creator_badge').textContent =
      owner.isOrg ? 'Creator \u00b7 institution \u00b7 first author' : 'Creator \u00b7 first author';
    // an organisation has no ORCID
    creatorOrcid.closest('.input-group').classList.toggle('d-none', owner.isOrg);
  }

  function refresh() {
    showCreator();
    validate();
  }

  // what is saved, in the hidden global_contributor_* inputs
  function sync() {
    const list = rows();
    const join = values => values.map(v => v.trim()).join(';');
    document.getElementById('global_contributor_name').value = join(list.map(tr => tr._fields.name.value));
    document.getElementById('global_contributor_email').value = join(list.map(tr => tr._fields.email.value));
    document.getElementById('global_contributor_institution').value = join(list.map(tr => tr._fields.institution.value));
    const roles = list.map(roleValue);
    let role = '';
    if (!changed) role = config.original_role || '';
    // a dataset without contributor_role gets one only when a role other
    // than author is chosen
    // EMSO: every contributor needs a role (EMSO Metadata Specifications)
    else if (DATACITE || config.original_role != null || roles.some(r => isoRole(r) !== 'author'))
      role = roles.map(r => r.trim()).join(config.role_separator || ';');   // EMSO: spaces
    document.getElementById('global_contributor_role').value = role;

    // ORCID iDs, as bare iDs; contributor_orcid only when someone has one
    const orcids = list.map(tr => normalizeOrcid(tr._fields.orcid.value) ?? tr._fields.orcid.value.trim());
    document.getElementById('global_contributor_orcid').value =
      orcids.some(Boolean) ? orcids.join(';') : '';
    document.getElementById('global_creator_orcid').value =
      normalizeOrcid(creatorOrcid.value) ?? creatorOrcid.value.trim();
  }

  document.getElementById('contributors_add').addEventListener('click', () => {
    changed = true;
    addRow({}, true);
    refresh();
  });
  orcidInput(creatorOrcid);
  creatorOrcid.addEventListener('input', refresh);
  ['global_creator_name', 'global_creator_email', 'global_institution', 'global_creator_type', 'global_title'].forEach(id => {
    const input = document.getElementById(id);
    input?.addEventListener('input', refresh);
    input?.addEventListener('change', refresh);
  });

  (config.rows || []).forEach(person => addRow(person));
  rows().forEach(tr => { tr._shown = true; });   // saved rows: show their errors now
  refresh();
  // collapsed unless something must be fixed
  if (!validate()) open();

  return { sync, validate, open, hasRows: () => rows().length > 0 };
})();

function syncContributorInputs() {
  contributorsTable?.sync();
}

// before saving: the row checks (their messages block the save like any
// invalid field, and open the card to show them); false when there is no
// contributor at all
function validateContributors() {
  if (!contributorsTable) return true;
  if (!contributorsTable.validate()) contributorsTable.open();
  return contributorsTable.hasRows();
}

// the creator is one person or one organisation (same rule as api.py's
// creator_name_error): the other people go in contributor_name
$(document).ready(() => {
  const creatorFields = ['global_creator_name', 'global_creator_email']
    .map(id => document.getElementById(id)).filter(Boolean);
  function validateCreator(el) {
    el.setCustomValidity(el.value.includes(';')
      ? 'One person or one organisation only: put the other people in contributor_name.'
      : '');
  }
  creatorFields.forEach(el => {
    el.addEventListener('input', () => validateCreator(el));
    validateCreator(el);
  });
});
