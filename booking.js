const bookingForm = document.querySelector("#booking-form");
const serviceSelect = document.querySelector("#service");
const bookingMessage = document.querySelector("#booking-message");
const bookingSubmit = document.querySelector("#booking-submit");
const bookingSuccess = document.querySelector("#booking-success");
const notes = document.querySelector("#notes");
const notesLength = document.querySelector("#notes-length");

function setMinimumAppointmentTime() {
  const now = new Date();
  now.setMinutes(now.getMinutes() + 1);
  now.setSeconds(0, 0);
  const localValue = new Date(now.getTime() - now.getTimezoneOffset() * 60_000)
    .toISOString()
    .slice(0, 16);
  document.querySelector("#appointment-time").min = localValue;
}

async function loadBookingServices() {
  try {
    const response = await fetch("/api/services", { cache: "no-store" });
    const result = await window.readWashFlowApiResponse(response);
    if (!response.ok) throw new Error(result.error || "Could not load services.");
    serviceSelect.replaceChildren(new Option("Choose a wash service", ""));
    for (const service of result.services) {
      serviceSelect.add(new Option(service.name, service.name));
    }
  } catch (error) {
    serviceSelect.replaceChildren(new Option("Services unavailable", ""));
    bookingMessage.textContent = error.message;
  }
}

notes.addEventListener("input", () => {
  notesLength.textContent = notes.value.length;
});

bookingForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  bookingSubmit.disabled = true;
  bookingMessage.textContent = "";
  const formData = new FormData(bookingForm);

  try {
    const appointmentAt = new Date(formData.get("appointmentAt"));
    if (Number.isNaN(appointmentAt.getTime())) throw new Error("Choose a valid appointment time.");
    const response = await fetch("/api/bookings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        customerName: formData.get("customerName"),
        phone: formData.get("phone"),
        service: formData.get("service"),
        appointmentAt: appointmentAt.toISOString(),
        plate: formData.get("plate"),
        notes: formData.get("notes"),
      }),
    });
    const result = await window.readWashFlowApiResponse(response);
    if (!response.ok) throw new Error(result.error || "Could not send this appointment request.");
    document.querySelector("#success-name").textContent = result.booking.customerName;
    document.querySelector("#success-reference").textContent = result.booking.reference;
    bookingForm.hidden = true;
    document.querySelector(".booking-card-heading").hidden = true;
    bookingSuccess.hidden = false;
  } catch (error) {
    bookingMessage.textContent = error.message;
  } finally {
    bookingSubmit.disabled = false;
  }
});

setMinimumAppointmentTime();
loadBookingServices();
