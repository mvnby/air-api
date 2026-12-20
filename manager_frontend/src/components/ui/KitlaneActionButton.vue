<script setup lang="ts">
import { ref } from 'vue';

withDefaults(defineProps<{
  variant?: 'neutral' | 'primary' | 'danger';
  density?: 'normal' | 'compact';
  appearance?: 'outlined' | 'plain';
  type?: 'button' | 'submit' | 'reset';
}>(), {
  variant: 'neutral',
  density: 'normal',
  appearance: 'outlined',
  type: 'button',
});

const button = ref<HTMLButtonElement | null>(null);
defineExpose({
  focus: (options?: FocusOptions) => button.value?.focus(options),
});
</script>

<template>
  <button
    ref="button"
    :type="type"
    class="kitlane-button"
    :class="{
      'kitlane-button--compact': density === 'compact',
      'kitlane-button--plain': appearance === 'plain',
      'kitlane-button--primary': variant === 'primary',
      'kitlane-button--danger': variant === 'danger',
    }"
  ><slot /></button>
</template>
