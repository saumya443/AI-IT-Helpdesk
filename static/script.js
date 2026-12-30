const $ = (selector) => document.querySelector(selector);
let pendingTicketOffer = null;

try {
  pendingTicketOffer = JSON.parse(sessionStorage.getItem("pending-ticket-offer") || "null");
} catch {
  pendingTicketOffer = null;
}

async function api(url, options = {}) {
  const isForm = options.body instanceof FormData;
  const response = await fetch(url, {
    credentials: "same-origin",
    ...options,
    headers: {
      ...(isForm ? {} : { "Content-Type": "application/json" }),
      ...(options.headers || {}),
    },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && !location.pathname.startsWith("/login")) {
      location.href = "/login";
    }
    throw new Error(data.detail || `The request failed (${response.status}).`);
  }
  return data;
}

function showMessage(element, message, success = false) {
  if (!element) return;
  element.textContent = message;
  element.classList.toggle("success", success);
}

function notify(message, success = false) {
  const region = $("#toast-region");
  if (!region) return;
  const toast = document.createElement("div");
  toast.className = `toast${success ? " toast-success" : ""}`;
  toast.textContent = message;
  region.append(toast);
  window.setTimeout(() => toast.remove(), 4200);
}

function makeElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function statusClass(status) {
  return status.toLowerCase().replace(/\s+/g, "-");
}

function addChatMessage(sender, text, sources = []) {
  const container = $("#chat-messages");
  if (!container) return null;
  const wrapper = makeElement("div", `message ${sender === "user" ? "user-message" : "assistant-message"}`);
  wrapper.append(makeElement("div", "message-label", sender === "user" ? "You" : "IT Assistant"));
  const bubble = makeElement("div", "message-bubble", text);
  wrapper.append(bubble);
  if (sources.length) {
    const sourceList = makeElement("div", "source-list");
    sources.forEach((source) => {
      const file = (source.source || "Document").split(/[\\/]/).pop();
      const page = source.page !== null && source.page !== undefined ? ` · p. ${Number(source.page) + 1}` : "";
      sourceList.append(makeElement("span", "source-tag", `${file}${page}`));
    });
    wrapper.append(sourceList);
  }
  container.append(wrapper);
  container.scrollTop = container.scrollHeight;
  return wrapper;
}

async function loadMyTickets() {
  const list = $("#my-tickets");
  if (!list) return;
  try {
    const tickets = await api("/api/tickets");
    list.replaceChildren();
    if (!tickets.length) {
      list.append(makeElement("p", "empty-state", "You don't have any tickets yet."));
      return;
    }
    tickets.forEach((ticket) => {
      const item = makeElement("div", "list-item");
      item.append(makeElement("div", "list-item-title", `#${ticket.ticket_id} · ${ticket.issue}`));
      const meta = makeElement("div", "list-item-meta");
      meta.append(makeElement("span", `status-pill ${statusClass(ticket.status)}`, ticket.status));
      meta.append(makeElement("span", "", new Date(ticket.created_at).toLocaleDateString()));
      item.append(meta);
      list.append(item);
    });
  } catch (error) {
    list.replaceChildren(makeElement("p", "empty-state error-text", error.message));
  }
}

async function loadHistory() {
  const list = $("#chat-history");
  if (!list) return;
  try {
    const history = await api("/api/history");
    list.replaceChildren();
    if (!history.length) {
      list.append(makeElement("p", "empty-state", "Your recent messages will appear here."));
      return;
    }
    history.slice(-12).reverse().forEach((item) => {
      const row = makeElement("div", "list-item");
      row.append(makeElement("div", "history-sender", item.sender));
      row.append(makeElement("div", "list-item-title", item.message));
      list.append(row);
    });
  } catch (error) {
    list.replaceChildren(makeElement("p", "empty-state error-text", error.message));
  }
}

function renderDocuments(documents) {
  const container = $("#document-list");
  const count = $("#document-count");
  container.replaceChildren();
  if (count) count.textContent = String(documents.length);
  if (!documents.length) {
    container.append(makeElement("p", "empty-state", "No PDFs uploaded yet. Add a guide to make it searchable."));
    return;
  }
  const table = document.createElement("table");
  table.className = "data-table document-table";
  const head = document.createElement("thead");
  const headerRow = document.createElement("tr");
  ["Document", "Added", "Actions"].forEach((label) => headerRow.append(makeElement("th", "", label)));
  head.append(headerRow);
  const body = document.createElement("tbody");
  documents.forEach((item) => {
    const row = document.createElement("tr");
    const nameCell = makeElement("td");
    const title = makeElement("strong", "table-title", item.display_name);
    nameCell.append(title);
    if (item.is_sample) nameCell.append(makeElement("span", "sample-badge", "Sample"));
    const dateCell = makeElement("td", "table-date", new Date(item.uploaded_at).toLocaleDateString());
    const actions = makeElement("td", "table-actions");
    const replaceButton = makeElement("button", "button mini-button secondary", "Replace");
    replaceButton.type = "button";
    replaceButton.addEventListener("click", () => selectReplacement(item));
    const deleteButton = makeElement("button", "button mini-button danger-button", "Delete");
    deleteButton.type = "button";
    deleteButton.addEventListener("click", () => deleteDocument(item));
    actions.append(replaceButton, deleteButton);
    row.append(nameCell, dateCell, actions);
    body.append(row);
  });
  table.append(head, body);
  container.append(table);
}

function renderTickets(tickets) {
  const container = $("#admin-tickets");
  container.replaceChildren();
  if (!tickets.length) {
    container.append(makeElement("p", "empty-state", "No employee support tickets yet."));
    return;
  }
  const table = document.createElement("table");
  table.className = "data-table ticket-table";
  const head = document.createElement("thead");
  const headerRow = document.createElement("tr");
  ["Ticket", "Employee", "Issue", "Created", "Status"].forEach((label) => headerRow.append(makeElement("th", "", label)));
  head.append(headerRow);
  const body = document.createElement("tbody");
  tickets.forEach((ticket) => {
    const row = document.createElement("tr");
    row.append(makeElement("td", "ticket-number", `#${ticket.ticket_id}`));
    const employee = makeElement("td");
    employee.append(makeElement("strong", "table-title", ticket.name));
    employee.append(makeElement("span", "table-subtitle", ticket.email));
    row.append(employee);
    row.append(makeElement("td", "issue-cell", ticket.issue));
    row.append(makeElement("td", "table-date", new Date(ticket.created_at).toLocaleDateString()));
    const statusCell = document.createElement("td");
    const select = document.createElement("select");
    select.className = `status-select ${statusClass(ticket.status)}`;
    select.setAttribute("aria-label", `Status for ticket ${ticket.ticket_id}`);
    ["Open", "In Progress", "Resolved"].forEach((value) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = value;
      option.selected = value === ticket.status;
      select.append(option);
    });
    select.addEventListener("change", async () => {
      const previous = ticket.status;
      select.disabled = true;
      try {
        await api(`/api/admin/tickets/${ticket.ticket_id}`, {
          method: "PATCH",
          body: JSON.stringify({ status: select.value }),
        });
        ticket.status = select.value;
        select.className = `status-select ${statusClass(ticket.status)}`;
        notify(`Ticket #${ticket.ticket_id} updated.`, true);
      } catch (error) {
        select.value = previous;
        notify(error.message);
      } finally {
        select.disabled = false;
      }
    });
    statusCell.append(select);
    row.append(statusCell);
    body.append(row);
  });
  table.append(head, body);
  container.append(table);
}

async function loadAdminDocuments() {
  try {
    renderDocuments(await api("/api/admin/documents"));
  } catch (error) {
    $("#document-list").replaceChildren(makeElement("p", "empty-state error-text", error.message));
  }
}

async function loadAdminTickets() {
  try {
    renderTickets(await api("/api/admin/tickets"));
  } catch (error) {
    $("#admin-tickets").replaceChildren(makeElement("p", "empty-state error-text", error.message));
  }
}

function selectReplacement(item) {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = ".pdf,application/pdf";
  input.addEventListener("change", async () => {
    const file = input.files[0];
    if (!file) return;
    const formData = new FormData();
    formData.append("file", file);
    showMessage($("#upload-message"), `Replacing ${item.display_name} and re-indexing…`);
    try {
      const result = await api(`/api/admin/documents/${item.document_id}`, {
        method: "PUT",
        body: formData,
      });
      showMessage($("#upload-message"), result.message, true);
      await loadAdminDocuments();
    } catch (error) {
      showMessage($("#upload-message"), error.message);
    }
  });
  input.click();
}

async function deleteDocument(item) {
  if (!window.confirm(`Remove "${item.display_name}" and its indexed content?`)) return;
  try {
    const result = await api(`/api/admin/documents/${item.document_id}`, { method: "DELETE" });
    showMessage($("#upload-message"), result.message, true);
    await loadAdminDocuments();
  } catch (error) {
    showMessage($("#upload-message"), error.message);
  }
}

async function loadDashboard() {
  const role = document.body.dataset.role;
  if (role === "employee") {
    await loadHistory();
    if (pendingTicketOffer && pendingTicketOffer.offer_id && pendingTicketOffer.issue) {
      $("#ticket-confirmation").hidden = false;
    }
  } else if (role === "admin") {
    await loadAdminDocuments();
  }
}

function showDashboardSection(link) {
  const role = document.body.dataset.role;
  const view = role === "admin" ? $("#admin-view") : $("#employee-view");
  const sectionId = link.dataset.section;
  view.querySelectorAll(".dashboard-section").forEach((section) => {
    section.hidden = section.id !== sectionId;
  });
  document.querySelectorAll(".nav-link").forEach((item) => {
    item.classList.toggle("active", item === link);
  });
  $("#sidebar")?.classList.remove("sidebar-open");

  if (role === "admin" && sectionId === "admin-tickets-view") {
    loadAdminTickets();
  } else if (role === "admin") {
    loadAdminDocuments();
  } else if (sectionId === "employee-tickets-view") {
    loadMyTickets();
  }

  document.querySelector(link.hash)?.scrollIntoView({ block: "start" });
}

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-password-toggle]").forEach((toggle) => {
    const input = document.getElementById(toggle.dataset.passwordToggle);
    if (!input) return;
    toggle.addEventListener("click", () => {
      const showPassword = input.type === "password";
      input.type = showPassword ? "text" : "password";
      toggle.setAttribute("aria-label", showPassword ? "Hide password" : "Show password");
      toggle.setAttribute("aria-pressed", String(showPassword));
    });
  });

  document.querySelectorAll(".nav-link").forEach((link) => {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      showDashboardSection(link);
    });
  });
  $("#mobile-menu")?.addEventListener("click", () => $("#sidebar")?.classList.toggle("sidebar-open"));
  $("#pdf-file")?.addEventListener("change", () => {
    const file = $("#pdf-file").files[0];
    if (file) $("#selected-file-name").textContent = file.name;
  });

  $("#login-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const message = $("#form-message");
    showMessage(message, "");
    try {
      await api("/api/login", {
        method: "POST",
        body: JSON.stringify({ email: $("#email").value, password: $("#password").value }),
      });
      location.href = "/dashboard";
    } catch (error) {
      showMessage(message, error.message);
    }
  });

  $("#register-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const message = $("#form-message");
    showMessage(message, "");
    try {
      await api("/api/register", {
        method: "POST",
        body: JSON.stringify({
          name: $("#name").value,
          email: $("#email").value,
          password: $("#password").value,
        }),
      });
      showMessage(message, "Account created. You can now sign in.", true);
      window.setTimeout(() => { location.href = "/login"; }, 900);
    } catch (error) {
      showMessage(message, error.message);
    }
  });

  $("#logout-button")?.addEventListener("click", async () => {
    try {
      await api("/api/logout", { method: "POST", body: "{}" });
      location.href = "/login";
    } catch (error) {
      notify(error.message);
    }
  });

  $("#chat-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = $("#chat-input");
    const button = $("#send-button");
    const message = input.value.trim();
    if (!message) return;
    addChatMessage("user", message);
    input.value = "";
    button.disabled = true;
    button.innerHTML = "<span class=\"spinner\" aria-hidden=\"true\"></span><span>Thinking</span>";
    const pending = addChatMessage("assistant", "Searching the IT guides and preparing a grounded answer…");
    pending?.classList.add("typing-message");
    try {
      const result = await api("/api/chat", {
        method: "POST",
        body: JSON.stringify({ message }),
      });
      pending?.remove();
      addChatMessage("assistant", result.answer, result.sources);
      pendingTicketOffer = result.ticket_offer && result.ticket_offer_id
        ? { issue: result.ticket_offer, offer_id: result.ticket_offer_id }
        : null;
      if (pendingTicketOffer) {
        sessionStorage.setItem("pending-ticket-offer", JSON.stringify(pendingTicketOffer));
      } else {
        sessionStorage.removeItem("pending-ticket-offer");
      }
      $("#ticket-confirmation").hidden = !pendingTicketOffer;
      await loadHistory();
    } catch (error) {
      pending?.remove();
      addChatMessage("assistant", error.message);
    } finally {
      button.disabled = false;
      button.innerHTML = "<span>Send</span><span aria-hidden=\"true\">↑</span>";
      input.focus();
    }
  });

  async function respondToTicketOffer(confirmed) {
    if (!pendingTicketOffer) return;
    const confirmButton = $("#confirm-ticket");
    const declineButton = $("#decline-ticket");
    confirmButton.disabled = true;
    declineButton.disabled = true;
    try {
      const result = await api("/api/tickets/confirm", {
        method: "POST",
        body: JSON.stringify({
          offer_id: pendingTicketOffer.offer_id,
          confirmed,
        }),
      });
      addChatMessage("assistant", result.message);
      pendingTicketOffer = null;
      sessionStorage.removeItem("pending-ticket-offer");
      $("#ticket-confirmation").hidden = true;
      await Promise.all([loadMyTickets(), loadHistory()]);
    } catch (error) {
      notify(error.message);
    } finally {
      confirmButton.disabled = false;
      declineButton.disabled = false;
    }
  }
  $("#confirm-ticket")?.addEventListener("click", () => respondToTicketOffer(true));
  $("#decline-ticket")?.addEventListener("click", () => respondToTicketOffer(false));
  $("#refresh-tickets")?.addEventListener("click", loadMyTickets);
  $("#refresh-admin-tickets")?.addEventListener("click", loadAdminTickets);

  $("#upload-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = $("#pdf-file").files[0];
    if (!file) return;
    const button = $("#upload-button");
    button.disabled = true;
    button.textContent = "Indexing…";
    showMessage($("#upload-message"), "Uploading and indexing the PDF. This may take a moment.");
    try {
      const formData = new FormData();
      formData.append("file", file);
      const result = await api("/api/admin/documents", { method: "POST", body: formData });
      showMessage($("#upload-message"), result.message, true);
      $("#upload-form").reset();
      $("#selected-file-name").textContent = "Choose a troubleshooting guide";
      await loadAdminDocuments();
    } catch (error) {
      showMessage($("#upload-message"), error.message);
    } finally {
      button.disabled = false;
      button.textContent = "Upload and index";
    }
  });

  loadDashboard();
});
