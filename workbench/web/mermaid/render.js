"use strict";

if (window.mermaid && parent !== window) {
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: "strict",
    htmlLabels: false,
    flowchart: {htmlLabels: false},
    suppressErrorRendering: true,
  });

  window.addEventListener("message", async event => {
    if (event.source !== parent || event.origin !== location.origin) return;
    const {id, source} = event.data;
    let image;
    const container = document.createElement("div");
    document.body.append(container);
    try {
      if (!/^\s*(?:flowchart\b|sequenceDiagram\b)/.test(source) || /%%\s*\{/.test(source)) return;
      const {svg} = await mermaid.render("diagram-" + id, source, container);
      const doc = new DOMParser().parseFromString(svg, "image/svg+xml");
      const root = doc.documentElement;
      if (root.localName !== "svg" || root.namespaceURI !== "http://www.w3.org/2000/svg" ||
          doc.querySelector("a, script, foreignObject, image, iframe, animate, animateMotion, animateTransform, set")) return;
      for (const node of doc.querySelectorAll("*")) {
        for (const attr of node.attributes) {
          if (/^on/i.test(attr.localName) ||
              (attr.localName === "href" && !attr.value.startsWith("#"))) return;
        }
      }
      const [, , width, height] = (root.getAttribute("viewBox") || "").trim().split(/\s+/).map(Number);
      if (![width, height].every(n => Number.isFinite(n) && n > 0)) return;
      root.setAttribute("width", Math.ceil(width));
      root.setAttribute("height", Math.ceil(height));
      image = new XMLSerializer().serializeToString(root);
    } catch {
      // The parent already shows the source as the fallback.
    } finally {
      container.remove();
      parent.postMessage({id, image}, event.origin);
    }
  });
  parent.postMessage("mermaid-ready", location.origin);
}
