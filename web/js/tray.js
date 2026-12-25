// The picked tiles in a row under the grid, in word order. Drag one (mouse, pen or finger) or press the
// arrow keys on it to move it. Shared by the solo game and multiplayer. All text goes in with textContent (S8).

const SLOP = 4; // px a pointer has to travel before a press counts as a drag

// onReorder gets the chips' ids in their new order.
export function createTray(el, onReorder) {
  let drag = null; // { chip, pointerId, startX, grab, moved }
  let locked = false;

  const ids = () => [...el.children].map((chip) => chip.dataset.id);

  function chipFor(id, text) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip";
    chip.dataset.id = id;
    chip.textContent = text;
    return chip;
  }

  function drop() {
    if (!drag) return;
    const { chip } = drag;
    drag = null;
    delete chip.dataset.dragging;
    chip.style.removeProperty("--dx");
  }

  // Only the other chips move in the page: moving the dragged one would lose the pointer capture.
  function follow(x) {
    const { chip, grab } = drag;
    const left = x - grab - el.getBoundingClientRect().left;
    const centre = left + chip.offsetWidth / 2;
    const middle = (other) => other.offsetLeft + other.offsetWidth / 2;
    while (chip.previousElementSibling && centre < middle(chip.previousElementSibling)) {
      chip.after(chip.previousElementSibling);
    }
    while (chip.nextElementSibling && centre > middle(chip.nextElementSibling)) {
      chip.before(chip.nextElementSibling);
    }
    chip.style.setProperty("--dx", `${left - chip.offsetLeft}px`);
  }

  el.addEventListener("pointerdown", (event) => {
    const chip = event.target.closest(".chip");
    if (!chip || drag || locked || !event.isPrimary || event.button !== 0) return;
    event.preventDefault(); // no text selection, and no focus left behind to swallow Enter
    chip.setPointerCapture(event.pointerId);
    const grab = event.clientX - chip.getBoundingClientRect().left;
    drag = { chip, pointerId: event.pointerId, startX: event.clientX, grab, moved: false, before: ids() };
  });

  el.addEventListener("pointermove", (event) => {
    if (!drag || event.pointerId !== drag.pointerId) return;
    if (!drag.moved && Math.abs(event.clientX - drag.startX) < SLOP) return;
    drag.moved = true;
    drag.chip.dataset.dragging = "true";
    follow(event.clientX);
  });

  el.addEventListener("pointerup", (event) => {
    if (!drag || event.pointerId !== drag.pointerId) return;
    const { before } = drag;
    drop();
    const after = ids();
    if (after.join() !== before.join()) onReorder(after);
  });

  el.addEventListener("pointercancel", (event) => {
    if (!drag || event.pointerId !== drag.pointerId) return;
    const { before } = drag;
    drop();
    el.append(...before.map((id) => el.querySelector(`[data-id="${id}"]`)));
  });

  el.addEventListener("keydown", (event) => {
    const chip = event.target.closest(".chip");
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!chip || !step || drag || locked) return;
    event.preventDefault();
    const order = ids();
    const from = order.indexOf(chip.dataset.id);
    const to = from + step;
    if (to < 0 || to >= order.length) return;
    [order[from], order[to]] = [order[to], order[from]];
    onReorder(order);
    el.querySelector(`[data-id="${chip.dataset.id}"]`).focus();
  });

  // items: [{ id, text }] in word order. Chips are kept by id, so a redraw (the match redraws on the
  // others' moves) leaves a running drag alone.
  return function render(items, disabled = false) {
    locked = disabled;
    const wanted = items.map((item) => item.id);
    if (drag && !disabled && [...wanted].sort().join() === ids().sort().join()) return;
    drop();
    const old = new Map([...el.children].map((chip) => [chip.dataset.id, chip]));
    const chips = items.map(({ id, text }) => {
      const chip = old.get(id) || chipFor(id, text);
      chip.textContent = text;
      chip.disabled = disabled;
      chip.setAttribute("aria-description", "Drag, or press the left and right arrow keys, to move it");
      return chip;
    });
    if (chips.length !== el.children.length || chips.some((chip, i) => el.children[i] !== chip)) {
      el.replaceChildren(...chips);
    }
  };
}
