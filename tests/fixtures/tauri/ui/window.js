document.addEventListener("keydown", event => {
  if (event.key.toLowerCase() === "z") {
    document.documentElement.classList.add("marked");
    document.querySelector("output").textContent = "Input received";
  }
});
