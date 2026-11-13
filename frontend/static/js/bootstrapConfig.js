window.addEventListener('load', function () {
    // enable bootstrap tooltips
  const tooltipTriggerList = document.querySelectorAll('[data-bs-toggle="tooltip"]');
  const tooltipList = [...tooltipTriggerList].map(tooltipTriggerEl => new bootstrap.Tooltip(tooltipTriggerEl));

  // buttons whose data-bs-toggle is already taken (e.g. by a modal) mark
  // themselves with data-cms-tooltip and keep the text in title; the title
  // is passed explicitly because data-bs-title may hold the modal's title.
  // Hover only, so the tooltip doesn't stay up after the click.
  document.querySelectorAll('[data-cms-tooltip]').forEach(el =>
    new bootstrap.Tooltip(el, { title: el.getAttribute('title'), trigger: 'hover' }));

  // enable bootstrap popovers
  const popoverTriggerList = document.querySelectorAll('[data-bs-toggle="popover"]');
  const popoverList = [...popoverTriggerList].map(popoverTriggerEl => new bootstrap.Popover(popoverTriggerEl));
})