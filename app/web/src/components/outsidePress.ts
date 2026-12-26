/**
 * A click outside a panel closes it. A press that began inside is not a click outside.
 *
 * The browser gives a click to the nearest element that holds both ends of the press. Choose text
 * in the account panel with the mouse, let go past its edge, and that element is the backdrop: the
 * panel closed under the text (`todo.md` §53, 24). So the press itself is asked where it began.
 */

type Press = { target: unknown; currentTarget: unknown };

export function outsidePress(began: { current: boolean }, close: () => void) {
  return {
    onPointerDown: (event: Press) => {
      began.current = event.target === event.currentTarget;
    },
    onClick: (event: Press) => {
      const outside = began.current && event.target === event.currentTarget;
      began.current = false;
      if (outside) close();
    },
  };
}
