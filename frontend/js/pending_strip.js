export const PendingStrip = {
  props: ["actions"],
  emits: ["cut"],
  template: `
    <div class="cut-row">
      <span class="cut-label">切口</span>
      <button
        v-for="act in actions"
        :key="act.label"
        class="ghost-btn"
        type="button"
        @click="$emit('cut', act.cut, act.extra || {})"
      >{{ act.label }}</button>
    </div>
  `,
};
