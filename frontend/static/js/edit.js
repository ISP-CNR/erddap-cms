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

function save(id) {

  var tabEl = document.querySelector('button[data-bs-toggle="tab"].active');

  // tabEl is null in user view.
  if(tabEl == null || tabEl.id == 'nav-form-tab') {
    // check form validity
    var form = document.getElementById("datasetForm");
    if (form.checkValidity() === false){
        // some fields (e.g. contributor_institution, hidden behind its
        // TomSelect widget) cannot show the browser's own message: list them
        // (only fields of this form: "New attribute name" belongs to another)
        const problems = [...form.querySelectorAll(':invalid')]
          .filter(el => el.form === form && el.validationMessage)
          .map(el => `${el.name || el.id}: ${el.validationMessage}`);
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


function getDataVarAttrObjectForXML(dataVarAttributes) { //dataVarAttributes is an object
  let newDataVarAttributes = {};

  Object.keys(dataVarAttributes).forEach(key => {
    
    let tempArray = dataVarAttributes[key];
    //skip empty field before save
    tempArray = tempArray.filter(x =>  x.value !== "").map(x => { return { "att": { "@name" : x.name , "#" : x.value }}}); //.filter(x =>  x.name !== "")
    let tempObject = { '#' : tempArray }

    newDataVarAttributes[key] = tempObject;
  });

  return newDataVarAttributes;
}

function generateXMLfromForm() {

  let globalInputs = document.querySelectorAll("[id^='global_']:is(input, select):not(.deleted_field)")
  let dataVarInputs = document.querySelectorAll("[id^='var_']:not(.deleted_field)");
  let dataVarAttributesInputs = document.querySelectorAll("[id^='varattr_']:not(.deleted_field)");

  let axisVarInputs = document.querySelectorAll("[id^='axis_var_']:not(.deleted_field)");
  let dataxisVarAttributesInputs = document.querySelectorAll("[id^='axis_varattr_']:not(.deleted_field)");

  // get JSobject version of the dataset xml file and updated the values with the form
  let data = datasetObj;

  if(data.dataset['@type'].includes("FromErddap")) {
    data.dataset.sourceUrl = document.getElementById('global_sourceUrl').value;
    const datasetXML = toXML(data, null, 2);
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
  const newDataVarAttributes = getDataVarAttrObjectForXML(dataVarAttributes);

  const newAxisVariables = getDataVariablesForXML(axisVariables);
  const newAxisVarAttributes = getDataVarAttrObjectForXML(axisVarAttributes);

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
    } else if (hasGcmd) {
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
    }
    const value = values
      ? values.join(el.dataset.join || ";")
      : (el === licenseInput ? licenseForXML : el.value);
    if (value != "") {
  
      const globalAttr = {
        "att": {
          "@name": el.name,
          "#": value
        }
      };
  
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

  const datasetXML = toXML(data, null, 2);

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

  const xml = toXML(data, null, 2);

  fetch(`${URL_PATH}/api/dataset/xml/save?id=${id}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json'
    },
    body: JSON.stringify({ text : xml })
  })
  .then(response => {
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

setTooltipMessage('contributor_name',
'contributor_name (from the ACDD metadata standard) is the <b>required</b> way to identify a person, organization, or project which contributed to this dataset (for example, the original creator of the data, before it was reprocessed by the creator of this dataset)');

setTooltipMessage('contributor_institution',
'contributor_institution (from the ACDD metadata standard) is a <b>required</b> global attribute with the short version of the name of the contributor institution.');

setTooltipMessage('contributor_email',
'contributor_email (from the ACDD metadata standard) is the <b>required</b> way to identify an email address (correctly formatted) that provides a way to contact the contributor.');

setTooltipMessage('license',
'license (from the ACDD metadata standard) is <b>required</b> global attribute with the license and/or usage restrictions.');

setTooltipMessage('cdm_timeseries_variables',
"cdm_timeseries_variables is <b>required</b> a comma-separated list generated by ERDDAP depending on the cdm_data_type, containing variables describing dataset features.");

$(document).ready(() => {
  const contributorEmail = document.getElementById('global_contributor_email');
  const contributorName = document.getElementById('global_contributor_name');
  const contributorInstitution = document.getElementById('global_contributor_institution');

  // contributor_name and contributor_email are badge fields (select
  // multiple), contributor_institution too: count the badges
  function entryCount(el) {
    return el.multiple
      ? Array.from(el.selectedOptions).filter(option => option.value.trim() !== '').length
      : el.value.split(';').filter(v => v.trim() !== '').length;
  }

  function validateContributorInstitutions() {
    const nameCount = entryCount(contributorName);

    const institutionCount = contributorInstitution.multiple
      ? Array.from(contributorInstitution.selectedOptions)
          .filter(option => option.value.trim() !== '').length
      : (contributorInstitution.value.trim() !== '' ? 1 : 0);

    const isValid = nameCount === institutionCount;

    contributorInstitution.setCustomValidity(
      isValid
        ? ''
        : 'The number of contributor institutions must match the number of contributor names.'
    );
  }

  contributorName.addEventListener('change', validateContributorInstitutions);
  contributorInstitution.addEventListener('change', validateContributorInstitutions);

  function validateContributorEmails() {
    const emailCount = entryCount(contributorEmail);
    const nameCount = entryCount(contributorName);

    const isValid = emailCount === nameCount;

    contributorEmail.setCustomValidity(
      isValid
        ? ''
        : 'The number of contributor emails must match the number of contributor names.'
    );

    // a badge field hides the select: mark its TomSelect box instead
    const shown = contributorEmail.tomselect ? contributorEmail.tomselect.wrapper : contributorEmail;
    shown.classList.toggle('is-valid', isValid);
    shown.classList.toggle('is-invalid', !isValid);
  }

  contributorEmail.addEventListener('change', validateContributorEmails);
  contributorName.addEventListener('change', validateContributorEmails);

  // also when the page opens: a dataset saved before these checks existed
  // may already have mismatched lists, and the server refuses to save it
  validateContributorInstitutions();
  validateContributorEmails();
});
