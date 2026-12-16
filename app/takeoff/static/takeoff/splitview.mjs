// BidSuite split view (design 11.2a "Split view", 11.6 keyboard; B83d2b2).
// Draws the PDF chosen beside a grid, one page at a time, with Previous and Next buttons and
// the arrow and Page Up / Page Down keys on the focused page. The PDF loads through the B13b
// checked download (permission-checked and logged on every open).
const box = document.getElementById("split-pdf");
if (box) {
  const $ = (id) => document.getElementById(id);
  const canvas = $("split-canvas"), status = $("split-page");
  const prev = $("split-prev"), next = $("split-next");
  let doc = null, number = 1, task = null;

  async function draw() {
    if (task) task.cancel();
    const page = await doc.getPage(number);
    const width = Math.max(box.clientWidth, 200);
    const scale = width / page.getViewport({ scale: 1 }).width;
    const viewport = page.getViewport({ scale });
    canvas.width = Math.floor(viewport.width);
    canvas.height = Math.floor(viewport.height);
    task = page.render({ canvasContext: canvas.getContext("2d"), viewport });
    try { await task.promise; } catch (e) { if (e && e.name !== "RenderingCancelledException") throw e; }
    status.textContent = `Page ${number} of ${doc.numPages}`;
    prev.disabled = number <= 1;
    next.disabled = number >= doc.numPages;
  }

  function turn(by) {
    const to = Math.min(Math.max(number + by, 1), doc ? doc.numPages : 1);
    if (doc && to !== number) { number = to; draw(); }
  }

  prev.addEventListener("click", () => turn(-1));
  next.addEventListener("click", () => turn(1));
  canvas.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); turn(-1); }
    if (e.key === "ArrowRight" || e.key === "PageDown") { e.preventDefault(); turn(1); }
  });
  try {
    const pdfjs = await import(box.dataset.pdfjs);
    pdfjs.GlobalWorkerOptions.workerSrc = box.dataset.worker;
    doc = await pdfjs.getDocument({ url: box.dataset.pdf, withCredentials: true }).promise;
    await draw();
  } catch (e) {
    status.textContent = "The document could not be drawn here. Use the download link below.";
    prev.disabled = next.disabled = true;
  }
}
