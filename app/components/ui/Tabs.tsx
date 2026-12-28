"use client";

import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";

export type TabItem<Id extends string = string> = {
  id: Id;
  label: string;
  content: ReactNode;
  disabled?: boolean;
};

export type TabsProps<Id extends string = string> = {
  id?: string;
  label: string;
  items: readonly TabItem<Id>[];
  selectedId: Id;
  onChange: (selectedId: Id) => void;
  renderPanels?: boolean;
};

export function Tabs<Id extends string>({
  id,
  label,
  items,
  selectedId,
  onChange,
  renderPanels = true,
}: TabsProps<Id>) {
  const generatedId = useId();
  const baseId = id ?? generatedId;
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const enabledIndices = items.flatMap((item, index) => item.disabled ? [] : [index]);
  const activeTab = items.find((item) => item.id === selectedId && !item.disabled)
    ?? items.find((item) => !item.disabled);
  const activeId = activeTab?.id;
  const classes = `ui-tabs${renderPanels ? "" : " ui-tabs--list-only"}`;

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, currentIndex: number) {
    let targetPosition: number;
    const currentPosition = enabledIndices.indexOf(currentIndex);

    switch (event.key) {
      case "ArrowRight":
        targetPosition = (currentPosition + 1) % enabledIndices.length;
        break;
      case "ArrowLeft":
        targetPosition = (currentPosition - 1 + enabledIndices.length) % enabledIndices.length;
        break;
      case "Home":
        targetPosition = 0;
        break;
      case "End":
        targetPosition = enabledIndices.length - 1;
        break;
      default:
        return;
    }

    const targetIndex = enabledIndices[targetPosition];
    if (targetIndex === undefined) return;

    event.preventDefault();
    onChange(items[targetIndex].id);
    tabRefs.current[targetIndex]?.focus();
  }

  return (
    <div className={classes}>
      <div className="ui-tabs-list" role="tablist" aria-label={label}>
        {items.map((item, index) => (
          <button
            type="button"
            key={item.id}
            id={`${baseId}-tab-${item.id}`}
            ref={(element) => { tabRefs.current[index] = element; }}
            className="ui-tabs-tab"
            role="tab"
            aria-selected={item.id === activeId}
            aria-controls={`${baseId}-panel-${item.id}`}
            tabIndex={item.id === activeId ? 0 : -1}
            disabled={item.disabled}
            onClick={() => onChange(item.id)}
            onKeyDown={(event) => handleKeyDown(event, index)}
          >
            {item.label}
          </button>
        ))}
      </div>
      {renderPanels && items.map((item) => (
        <section
          key={item.id}
          id={`${baseId}-panel-${item.id}`}
          className="ui-tabs-panel"
          role="tabpanel"
          aria-labelledby={`${baseId}-tab-${item.id}`}
          tabIndex={item.id === activeId ? 0 : -1}
          hidden={item.id !== activeId}
        >
          {item.content}
        </section>
      ))}
    </div>
  );
}
