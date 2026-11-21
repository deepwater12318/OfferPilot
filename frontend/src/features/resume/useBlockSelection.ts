import { useRef } from "react";

/**
 * Returns click and mouse-up handlers for a selectable resume block so both
 * single clicks and drag text selections trigger onSelectBlock exactly once.
 */
export function useBlockSelection(onSelectBlock: (blockId: string, text: string) => void) {
  const handledSelectionBlockRef = useRef<string | null>(null);

  return function getBlockInteractionProps(blockId: string, fullText: string) {
    return {
      onClick: () => {
        if (handledSelectionBlockRef.current === blockId) {
          handledSelectionBlockRef.current = null;
          return;
        }
        handledSelectionBlockRef.current = null;
        onSelectBlock(blockId, fullText);
      },
      onMouseUp: () => {
        const selected = window.getSelection()?.toString().trim();
        if (selected) {
          handledSelectionBlockRef.current = blockId;
          setTimeout(() => {
            if (handledSelectionBlockRef.current === blockId) {
              handledSelectionBlockRef.current = null;
            }
          }, 0);
          onSelectBlock(blockId, fullText);
        } else {
          handledSelectionBlockRef.current = null;
        }
      },
    };
  };
}
