import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import DesignGuide from '../src/design-guide/DesignGuide.vue'

describe('Kitlane design guide', () => {
  it('lets you switch themes and shows accessible examples of field states', async () => {
    const guide = mount(DesignGuide)
    const theme = guide.get('button[aria-pressed]')
    expect(theme.attributes('aria-pressed')).toBe('false')
    await theme.trigger('click')
    expect(theme.attributes('aria-pressed')).toBe('true')
    expect(guide.classes()).toContain('dark')

    const invalid = guide.get('#state-error')
    expect(guide.get('label[for="state-error"]').text()).toBe('Ошибка')
    expect(invalid.attributes('aria-invalid')).toBe('true')
    expect(invalid.attributes('aria-describedby')).toBe('hint-error')
    expect(guide.get('#hint-error').text()).toBe('Введите цену больше нуля.')
    expect(guide.get('#state-disabled').attributes()).toHaveProperty('disabled')
    expect(guide.get('#title-compact').classes()).toContain('kitlane-control--compact')
    expect(guide.get('#title-normal').classes()).not.toContain('kitlane-control--compact')
  })

  it('renders the actual Selection composition and keeps guide actions local', async () => {
    const guide = mount(DesignGuide)
    const add = guide.findAll('button').find(button => button.text() === 'Добавить пояснение')
    expect(add).toBeDefined()
    await add!.trigger('click')
    expect(guide.get('textarea[maxlength="500"]').classes()).toContain('kitlane-control--compact')

    await guide.get('button.kitlane-button--primary').trigger('click')
    expect(guide.get('[role="status"]').text()).toContain('Тестовые данные не сохраняются.')
  })
})
