
$(document).ready( function () {
  const table = $('#datasets_table')
    .DataTable({
      language: {
        info: 'Showing _START_ to _END_ of _TOTAL_ datasets',
        lengthMenu: '_MENU_ datasets per page',
        searchPlaceholder: 'Title, user or status…',
        infoEmpty: 'No datasets available',
        infoFiltered: '(filtered from _MAX_ total datasets)',
        zeroRecords: 'No dataset found - sorry'
      },
      scrollCollapse: true,
      scrollY: '70vh',
      pageLength : 25,
      lengthMenu: [10, 25, 50, 100],
      fixedHeader: {
        footer: true,
        headerOffset: 0
      },
      autoWidth: false,
      // columns: 0 dataset (title, users, summary), 1 status, 2 last modified, 3 actions
      columnDefs: [
        // status and date get just the room their content needs, actions
        // shrink to the buttons, the dataset column takes the rest
        { width: "9rem", targets: 1 },
        { width: "8rem", targets: 2 },
        { width: "1%", targets: 3 },
        { searchable: false, orderable: false, targets: 3 }
      ],
      order: [[2, 'desc']]
    });

  // with scrollY the header is a separate table whose column widths are
  // copied from the body only when the table is drawn: re-copy them whenever
  // the table changes width (window resized, side panel opened...), or the
  // headers end up over the wrong columns
  let resizeTimer;
  new ResizeObserver(() => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => table.columns.adjust(), 100);
  }).observe(table.table().container());
});
  

let loadingBlock = new Spinner(document.getElementById('loading-block'));
let btnCloseModal = document.getElementById('btn-close-modal');
let btnFileCloseModal = document.getElementById('btn-file-close-modal');
let btnFileUpload = document.getElementById('btn-add-new-datasetfromfile');
let fileUploadAlert = new Alert(document.getElementById('file-upload-alert'));
let fileField = document.querySelector('input[type="file"]');
function datasetNameInputOnChange(input) {
  document.getElementById('btn-add-new-dataset').disabled = !(input.value != "");   
}

function escapeHtml(text){
  var div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML;
}

// file validity and the preview's checks are decided by two independent async
// calls - the submit button only unlocks once both have reported a green result
var fileIsValid = false;
var previewChecksPassed = false;

function updateSubmitButtonState(){
  var ready = fileIsValid && previewChecksPassed;
  btnFileUpload.disabled = !ready;
  document.getElementById('dataset-form-rest').classList.toggle('d-none', !ready);
}

// station/coordinates info from the last file preview (null until it arrives,
// or if the server couldn't work it out), and the lowercased start of the file
// as a fallback for the latitude/longitude fields only
var previewStationInfo = null;
var fileTextLower = null;

function setFieldVisible(block, visible){
  block.style.display = visible ? '' : 'none';
  var input = block.querySelector('input');
  if (visible) { input.removeAttribute('disabled'); }
  else { input.setAttribute('disabled', 'disabled'); }
}

function formatDistance(metres){
  if (metres < 1000) { return 'about ' + (Math.round(metres / 10) * 10 || metres) + ' m'; }
  if (metres < 10000) { return 'about ' + (metres / 1000).toFixed(1).replace(/\.0$/, '') + ' km'; }
  return 'about ' + Math.round(metres / 1000).toLocaleString('en-US') + ' km';
}

// shows/hides the manual latitude/longitude fields, the Station ID field and the
// station notices - based on the same rules the server uses to build the XML,
// so it's re-run whenever the preview arrives or the dataset type changes
function updateStationFields(){
  var info = previewStationInfo;

  var hasLatitude = info ? info.has_latitude : (fileTextLower === null || fileTextLower.includes('latitude'));
  var hasLongitude = info ? info.has_longitude : (fileTextLower === null || fileTextLower.includes('longitude'));
  setFieldVisible(document.getElementById('latitude'), !hasLatitude);
  setFieldVisible(document.getElementById('longitude'), !hasLongitude);

  var type = document.getElementById('cdm_data_type').value;
  var isTimeSeries = (type === 'TimeSeries' || type === 'TimeSeriesProfile');

  var found = document.getElementById('station-found');
  var notice = document.getElementById('station-coordinates-notice');
  var stationBlock = document.getElementById('station');

  var stationColumn = info ? info.column : null;
  found.classList.toggle('d-none', !(isTimeSeries && stationColumn));
  found.textContent = stationColumn ? '✓ Site column: ' + stationColumn : '';

  var showNotice = !!(isTimeSeries && info && !stationColumn && info.coordinates_vary);
  notice.classList.toggle('d-none', !showNotice);
  if (showNotice) {
    document.getElementById('station-coordinates-numbers').textContent =
      'Found ' + info.positions.toLocaleString('en-US') + ' different latitude/longitude positions, spread over ' +
      formatDistance(info.spread_m) + '.';
  }

  // no station column -> optional short site code (empty = default, e.g. site_1)
  var needsStation = isTimeSeries && !stationColumn;
  stationBlock.classList.toggle('d-none', !needsStation);
  document.getElementById('station_id_input').disabled = !needsStation;
  if (info && info.default_station_id) {
    document.getElementById('station-default-id').textContent = info.default_station_id;
  }
}

function loadFilePreview(file){
  var previewBlock = document.getElementById('file-preview-block');
  var previewLoading = document.getElementById('file-preview-loading');
  var errorBlock = document.getElementById('file-preview-error');
  var contentBlock = document.getElementById('file-preview-content');

  previewChecksPassed = false;
  previewStationInfo = null;
  updateSubmitButtonState();

  previewBlock.classList.remove('d-none');
  previewLoading.classList.remove('d-none');
  errorBlock.classList.add('d-none');
  contentBlock.classList.add('d-none');
  document.getElementById('file-preview-success').classList.add('d-none');

  var formData = new FormData();
  formData.append('file', file);

  // the request is often near-instant on a local file, which makes the spinner
  // flash by too fast to register as "checks are running" - hold it for a
  // minimum stretch so the preliminary-checks step reads as a real step
  var MIN_LOADING_MS = 1200;
  var minDelay = new Promise(function(resolve){ setTimeout(resolve, MIN_LOADING_MS); });

  Promise.all([
    fetch(`${URL_PATH}/api/dataset/preview`, { method: 'POST', body: formData })
      .then(function(response){
        return response.json().then(function(data){ return { ok: response.ok, data: data }; });
      }),
    minDelay
  ]).then(function(results){
    var result = results[0];
    previewLoading.classList.add('d-none');

    if(!result.ok || result.data.result !== 'ok'){
      errorBlock.textContent = result.data.message || 'Could not preview this file.';
      errorBlock.classList.remove('d-none');
      previewChecksPassed = false;
      updateSubmitButtonState();
      return;
    }

    var data = result.data;
    document.getElementById('file-preview-summary').textContent =
      data.filename + ' · ' + data.row_count + ' rows · ' + data.column_count + ' columns · ' + data.file_size;

    var checksBlock = document.getElementById('file-preview-checks');
    checksBlock.innerHTML = '';
    (data.checks || []).filter(function(c){ return c.applicable !== false; }).forEach(function(c){
      var item = document.createElement('span');
      item.className = c.passed ? 'text-success' : 'text-danger';
      item.innerHTML = (c.passed ? '✓ ' : '✗ ') + escapeHtml(c.label);
      checksBlock.appendChild(item);
    });

    var warningsBlock = document.getElementById('file-preview-warnings');
    warningsBlock.innerHTML = '';
    (data.warnings || []).forEach(function(w){
      var alertDiv = document.createElement('div');
      alertDiv.className = 'alert alert-danger py-1 px-2';
      alertDiv.textContent = w.message;
      warningsBlock.appendChild(alertDiv);
    });

    var head = document.getElementById('file-preview-table-head');
    head.innerHTML = data.columns.map(function(c){ return '<th>' + escapeHtml(c) + '</th>'; }).join('');

    var body = document.getElementById('file-preview-table-body');
    body.innerHTML = data.rows.map(function(row){
      return '<tr>' + row.map(function(cell){ return '<td>' + escapeHtml(String(cell)) + '</td>'; }).join('') + '</tr>';
    }).join('');

    contentBlock.classList.remove('d-none');
    previewStationInfo = data.station || null;
    updateStationFields();
    previewChecksPassed = !!data.all_checks_passed;
    document.getElementById('file-preview-success').classList.toggle('d-none', !previewChecksPassed);
    updateSubmitButtonState();
  }).catch(function(){
    previewLoading.classList.add('d-none');
    errorBlock.textContent = 'Could not preview this file.';
    errorBlock.classList.remove('d-none');
    previewChecksPassed = false;
    updateSubmitButtonState();
  });
}

function checkNewDatasetfromFile(){
var file = document.getElementById('file');

fileUploadAlert.hide();
btnCloseModal.disabled = true;
fileIsValid = false;
previewChecksPassed = false;
updateSubmitButtonState();
btnFileCloseModal.disabled = true;
loadingBlock.setMessage("Checking file...");
loadingBlock.show();

if(file.files.length){
  loadFilePreview(file.files[0]);
} else {
  document.getElementById('file-preview-block').classList.add('d-none');
}

// Check file validity
isFileValid(file.files[0]).then(result => {
  if(!result.isValid){
    // the file is not valid, show the alert
    fileUploadAlert.setMessage(result.message);
    fileUploadAlert.show();
    fileIsValid = false;
  } else {
    // the file is valid, can be uploaded.
    fileIsValid = true;
    fileUploadAlert.hide();
  }
  updateSubmitButtonState();
  loadingBlock.hide();
  btnFileCloseModal.disabled = false;
  btnCloseModal.disabled = false;
});

if(file.files.length){
  var reader = new FileReader();
  reader.onload = async function (progressEvent) {
    content = this.result.toLowerCase();
    //title_summary = document.getElementById('title_summary');
     
    //summary_form=document.getElementById('summary_form');
    let mimeType = await getMimeType(file.files[0]);

    if (mimeType == "text/csv"|| mimeType == "application/vnd.ms-excel") {
      title_summary = document.getElementById('title_summary');
      title_summary.style.display = '';
      title_form=document.getElementById('title_form');
      title_form.setAttribute('required', 'true');
      summary_form.setAttribute('required','true');
      cdm_data_type=document.getElementById("cdm_data_type");
      option=cdm_data_type.options[cdm_data_type.selectedIndex].value;
      if (option=="Grid"){
        cdm_data_type.selectedIndex=0;
      }
      document.getElementById("grid_option").disabled = true; 
    }
    if (mimeType == "application/x-netcdf" || mimeType == "application/x-hdf5"){

      title_summary.style.display = 'none';
      title_form.removeAttribute('required');
      summary_form.removeAttribute('required');
      document.getElementById("grid_option").disabled = false; 
    }
    //console.log(file.files[0].type)
    // only a fallback for the latitude/longitude fields, used if the
    // preview couldn't tell (see updateStationFields)
    fileTextLower = (mimeType == "text/csv" || mimeType == "application/x-netcdf" || mimeType == "application/vnd.ms-excel") ? content : null;
    updateStationFields();
  };
  reader.readAsText(file.files[0].slice(0,10240));
}
}

function addNewDatasetfromFile(){

/*   var datasetNameInput = document.getElementById("datasetNameInput");
if(datasetNameInput.validity.patternMismatch){
  datasetNameInput.setCustomValidity("Only alphanumeric characters and underscores are allowed.");
  datasetNameInput.reportValidity();
  return
}else{
  datasetNameInput.setCustomValidity("");
} */

const formElement = document.getElementById("addNewDatasetfromfileForm");
if (!formElement.checkValidity()){
  formElement.reportValidity();
  return;
}
formElement.reportValidity();

const formData = new FormData(formElement);

// create the datasetID from the dataset name
let datasetNameInput = formData.get('title').trim().toLowerCase().replace(/ /g, '_').replace(/[^a-zA-Z0-9_]/g,'');
//formData.set("datasetNameInput", `${datasetNameInput}_${generateRandomId(6)}`);
formData.set("datasetNameInput", datasetNameInput);

var file = document.getElementById('file');

if(file.files.length){
  document.getElementById('btn-add-new-datasetfromfile').disabled = true;
  document.getElementById('progressbar-add-new-datasetfromfile').parentElement.style.display = '';
  document.getElementById('progressbar-add-new-datasetfromfile').setAttribute("aria-valuenow", 5);
  document.getElementById('progressbar-add-new-datasetfromfile').style.width = 5+"%";
  document.getElementById('progressbar-add-new-datasetfromfile').innerHTML = 5+"%";

  var reader = new FileReader();
  fileUploadAlert.hide();
  
  reader.onload = function(e){
    let request = new XMLHttpRequest();
    request.open('POST', `${URL_PATH}/api/dataset/newfromfile`); 
    request.responseType = 'json';
    
    request.upload.addEventListener('progress', function(e) {
      progress = Math.round(5 + (e.loaded / e.total)*90);
      document.getElementById('progressbar-add-new-datasetfromfile').setAttribute("aria-valuenow", progress);
      document.getElementById('progressbar-add-new-datasetfromfile').style.width = progress+"%";
      document.getElementById('progressbar-add-new-datasetfromfile').innerHTML = progress+"%";
    });
    
    request.addEventListener('load', function(e) {
      document.getElementById('btn-add-new-datasetfromfile').disabled = false;
      document.getElementById('progressbar-add-new-datasetfromfile').parentElement.style.display = 'none';
      if (request.status === 200 && request.response['result'] === "ok") {
        window.open(`${URL_PATH}`,'_self');
      } else {
        if(request.response['message']){
          fileUploadAlert.setMessage(request.response['message']);
        } else {
          fileUploadAlert.setMessage(JSON.stringify(request.response));
        }
        fileUploadAlert.show();
      }
    });
    
    request.send(formData);
  };
 
  reader.readAsDataURL(file.files[0]);
}

}

function closeModalHandler(){
fileField.value = "";
loadingBlock.hide();
fileUploadAlert.hide();
btnCloseModal.disabled = false;
btnFileUpload.disabled = true;
btnFileCloseModal.disabled = false;
}

function addNewDatasetFromERDDAP() {
let url = document.getElementById('erddap-url').value;

// the request to the server
let data = { "datasetURL": url }

fetch(`${URL_PATH}/api/dataset/newfromerddap`, {
  method: 'POST',
  headers: {
  'Content-Type': 'application/json'
  },
  body: JSON.stringify(data)
})
.then(response => response.json()) //convert response from json to js object
.then(data => {
  if(data.result == "ok"){
    window.open(`${URL_PATH}`,'_self');
  }
  if(data.result == "error"){
    alert(`Error: ${data.message}`)
  }
})
.catch(error => {
  console.error(error);
});

}

function validateURL(input){
  let isInputValid = input.checkValidity() && input.value != "";
  let btn = document.getElementById('btn-add-dataset-from-erddap');
  btn.disabled = !isInputValid;

  //TODO: check that is a real ERDDAP instance
  setValidity(input, isInputValid);
}

function downloadISOMetadata(button, justPublished = false){

let datasetFilename = button.getAttribute('data-bs-dataset-filename');

// justPublished: called by "Publish and export" once ERDDAP has reloaded
// the dataset, so the server does not ask to publish again
const data = {"datasetFilename": datasetFilename, "justPublished": justPublished};

fetch(`${URL_PATH}/api/dataset/iso19139`, {
  method: 'POST',
  headers: {
  'Content-Type': 'application/json'
  },
  body: JSON.stringify(data)
})
.then(async response => {
  // on an error the server answers with JSON or an HTML error page: don't
  // save that as the metadata file, tell the user instead
  if (!response.ok) {
    let message = `The server answered with status ${response.status}.`;
    let body = null;
    try {
      body = await response.json();
    } catch (e) {
      // not JSON (e.g. a 500 HTML page): keep the generic message
    }
    if (body && body.error) {
      message = body.error;
    }
    if (body && body.unpublished) {
      // saved but unpublished changes: offer to publish this dataset first
      // (only once validated, like Publish on the edit page)
      askPublishAndExport(button, body.validated !== false);
      return null;
    }
    throw new Error(message);
  }
  const notice = response.headers.get('X-ISO-Notice');
  return response.blob().then(blob => ({ blob, notice }));
})
.then(result => {
  if (!result) {
    return;
  }
  var url = window.URL.createObjectURL(result.blob);
  var link = document.createElement('a');
  document.body.appendChild(link);
  link.style = "display: none";
  link.href = url;
  link.download = `${datasetFilename}`;
  link.click();

  setTimeout(() => {
  window.URL.revokeObjectURL(url);
  link.remove(); } , 100);

  if (result.notice) {
    showMessageModal("ISO metadata exported", decodeURIComponent(result.notice));
  }
})
.catch(error => {
  console.error('Error:', error);
  showMessageModal("ISO metadata export failed", error.message);
});
}

// "Publish and export": publishes only this dataset (api/dataset/publishone
// waits until ERDDAP has reloaded it), then exports again
function askPublishAndExport(exportButton, validated) {
  const modalElement = document.getElementById('publishExportModal');
  const modal = bootstrap.Modal.getOrCreateInstance(modalElement);
  const status = document.getElementById('publishExportStatus');
  const oldButton = document.getElementById('publishExportButton');
  // a fresh button: no click handler left from an earlier dataset
  const button = oldButton.cloneNode(true);
  oldButton.replaceWith(button);
  button.disabled = false;
  status.classList.add('d-none');

  // not validated since the last save: no publishing from here, send the
  // user to the edit page to run Validate
  const editLink = document.getElementById('publishExportEditLink');
  editLink.href = exportButton.getAttribute('data-edit-url');
  document.getElementById('publishExportAsk').classList.toggle('d-none', !validated);
  document.getElementById('publishExportValidate').classList.toggle('d-none', validated);
  button.classList.toggle('d-none', !validated);
  editLink.classList.toggle('d-none', validated);

  button.addEventListener('click', () => {
    button.disabled = true;
    status.classList.remove('d-none');
    const data = {"datasetFilename": exportButton.getAttribute('data-bs-dataset-filename')};
    fetch(`${URL_PATH}/api/dataset/publishone`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(data)
    })
    .then(async response => {
      let body = null;
      try {
        body = await response.json();
      } catch (e) {
        // not JSON
      }
      if (!response.ok) {
        throw new Error((body && body.error) || `The server answered with status ${response.status}.`);
      }
      modal.hide();
      downloadISOMetadata(exportButton, true);
    })
    .catch(error => {
      console.error('Error:', error);
      modal.hide();
      showMessageModal("Publish failed", error.message);
    });
  });
  modal.show();
}

// to change the style of the table
function rowStyle(row, index) {
return {
  css: {
    "text-wrap" : "nowrap"
  }
}
}