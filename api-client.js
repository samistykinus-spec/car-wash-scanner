window.readWashFlowApiResponse = async function readWashFlowApiResponse(response) {
  const contentType = response.headers.get("content-type") || "";
  if (!contentType.toLowerCase().includes("application/json")) {
    throw new Error(
      "WashFlow received a web page instead of API data. Start the Python server with `python3 server.py serve` and open WashFlow through that server; static hosting such as GitHub Pages does not run the app API.",
    );
  }
  try {
    return await response.json();
  } catch {
    throw new Error("WashFlow received invalid API data. Restart the Python server and refresh the page.");
  }
};
