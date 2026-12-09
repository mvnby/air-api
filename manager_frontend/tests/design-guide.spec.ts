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
    expect(guide.get('label[for="state-error"]').text()).toBe('Цена, BYN')
    expect(invalid.attributes('aria-invalid')).toBe('true')
    expect(invalid.attributes('aria-describedby')).toBe('hint-error')
    expect(guide.get('#hint-error').text()).toBe('Введите цену больше нуля.')
    await invalid.setValue('1200,50')
    expect(invalid.attributes('aria-invalid')).toBeUndefined()
    expect(invalid.attributes('aria-describedby')).toBe('hint-error')
    expect(guide.get('label[for="state-error"]').text()).toBe('Цена, BYN')
    expect(guide.get('#hint-error').text()).toBe('Цена прошла проверку.')
    expect(guide.get('#state-disabled').attributes()).toHaveProperty('disabled')
    const compact = guide.get<HTMLInputElement>('#title-compact')
    const normal = guide.get<HTMLInputElement>('#title-normal')
    expect(compact.classes()).toContain('kitlane-control--compact')
    expect(normal.classes()).not.toContain('kitlane-control--compact')
    expect(compact.element.type).toBe(normal.element.type)
    expect(compact.element.value).toBe(normal.element.value)
    expect(guide.get('#guide-field-quantity').attributes()).toMatchObject({ type: 'number', inputmode: 'numeric', min: '1' })
  })

  it('renders the actual Selection composition and keeps guide actions local', async () => {
    const guide = mount(DesignGuide)
    const actualPrice = guide.get('section[aria-labelledby="selection"] input')
    expect(actualPrice.attributes()).toMatchObject({ type: 'text', inputmode: 'decimal' })
    const add = guide.findAll('button').find(button => button.text() === 'Добавить пояснение')
    expect(add).toBeDefined()
    await add!.trigger('click')
    expect(guide.get('textarea[maxlength="500"]').classes()).toContain('kitlane-control--compact')

    await guide.get('button.kitlane-button--primary').trigger('click')
    expect(guide.get('[role="status"]').text()).toContain('Тестовые данные не сохраняются.')
  })

  it('shows distinct icon meanings with named native buttons and only local feedback', async () => {
    const guide = mount(DesignGuide)
    const examples = guide.get('section[aria-labelledby="icons"]')
    const actions = examples.findAll('button')
    expect(actions.map((button) => button.attributes('aria-label'))).toEqual([
      'Добавить позицию',
      'Редактировать позицию',
      'Удалить позицию',
      'Перенести позицию в архив',
      'Применить изменения',
      'Создать копию позиции',
      'Другие действия с позицией',
    ])
    for (const button of actions) {
      expect(button.attributes('type')).toBe('button')
      expect(button.classes()).toContain('kitlane-button--compact')
      expect(button.get('svg[aria-hidden="true"]').attributes('focusable')).toBe('false')
    }

    const remove = examples.get('button[aria-label="Удалить позицию"]')
    const archive = examples.get('button[aria-label="Перенести позицию в архив"]')
    expect(remove.get('svg').classes()).toContain('lucide-trash-2')
    expect(archive.get('svg').classes()).toContain('lucide-archive')
    expect(remove.classes()).toContain('kitlane-button--danger')
    expect(archive.classes()).not.toContain('kitlane-button--danger')
    await archive.trigger('click')
    expect(examples.get('[aria-live="polite"]').text()).toBe(
      'Пример кнопки: Перенести позицию в архив. Тестовые данные не сохраняются.',
    )
  })
})
