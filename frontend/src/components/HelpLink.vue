<script setup lang="ts">
/**
 * A «?» beside a section or a panel: it opens the section of a guide that explains it
 * (`/help/<guide>#<section>`), in a new tab, so that whatever is being edited stays as
 * it is. `guide` and `section` are written as they are (a test checks that each leads to
 * a heading of `docs/`); `topic` is what it explains, for its name.
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  /** The guide: `views`, `editor`, `adr/0074-…`. */
  guide: string
  /** The heading's anchor in it, as GitHub makes it: `share-links`. */
  section?: string
  /** What it explains, in the interface's language: «Share links». */
  topic: string
}>()

const { t } = useI18n()

// The address as written, without the router: a «?» works in any page, and in any test.
const href = computed(
  () => `${import.meta.env.BASE_URL}help/${props.guide}${props.section ? `#${props.section}` : ''}`,
)
const name = computed(() => t('help.link', { topic: props.topic }))
</script>

<template>
  <a
    :href="href"
    class="help-link"
    target="_blank"
    rel="noopener"
    :aria-label="name"
    :title="name"
    :data-help="`${guide}#${section ?? ''}`"
    >?</a
  >
</template>

<style scoped>
.help-link {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-sizing: border-box;
  min-width: 24px;
  height: 24px;
  margin-inline: 4px;
  padding: 0 6px;
  border: 1px solid var(--fm-border);
  border-radius: 12px;
  color: var(--fm-accent);
  font-size: 0.85rem;
  font-weight: 600;
  line-height: 1;
  text-decoration: none;
  vertical-align: middle;
}

.help-link:hover {
  background: var(--fm-bg);
}

.help-link:focus-visible {
  outline: 2px solid var(--fm-accent);
  outline-offset: 2px;
}
</style>
