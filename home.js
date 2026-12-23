const serviceCards = document.querySelector("#service-cards");
const serviceError = document.querySelector("#service-error");

async function loadServices() {
  try {
    const response = await fetch("/api/services", { cache: "no-store" });
    const result = await window.readWashFlowApiResponse(response);
    if (!response.ok) throw new Error(result.error || "Could not load wash services.");
    serviceCards.replaceChildren();

    for (const [index, service] of result.services.entries()) {
      const card = document.createElement("article");
      card.className = "service-card";
      card.innerHTML = `<span class="service-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${index % 2 === 0 ? "m5 14 2-5.5A2.5 2.5 0 0 1 9.4 7h5.2A2.5 2.5 0 0 1 17 8.5l2 5.5M4 14h16v5H4zm3.5 5v2m9-2v2" : "M6 4v7m-2-3.5h4M16 4v4m-2-2h4M4 15h16l-2 5H6z"}"/></svg></span><h3>${escapeHtml(service.name)}</h3><p>${escapeHtml(service.description)}</p><a href="/book">Request this wash <span aria-hidden="true">→</span></a>`;
      serviceCards.append(card);
    }
  } catch (error) {
    serviceCards.replaceChildren();
    serviceError.textContent = error.message;
  }
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

loadServices();
