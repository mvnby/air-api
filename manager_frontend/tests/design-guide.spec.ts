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

  it('changes only the sample layout when switching the order view', async () => {
    const guide = mount(DesignGuide)
    const sample = guide.get('#order-view')
    const url = location.href
    const preference = localStorage.getItem('manager_orders_view')
    await sample.get('button[aria-label="Таблица"]').trigger('click')
    expect(sample.get('table').text()).toContain('Переговоры')
    await sample.get('button[aria-label="Канбан"]').trigger('click')
    expect(sample.find('table').exists()).toBe(false)
    expect(sample.text()).toContain('Переговоры')
    expect(location.href).toBe(url)
    expect(localStorage.getItem('manager_orders_view')).toBe(preference)
    guide.unmount()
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

  it('distinguishes duplication, simulated copying, removing from a collection and archiving', async () => {
    const guide = mount(DesignGuide)
    const examples = guide.get('section[aria-labelledby="icons"]')
    const variant = examples.get('[aria-labelledby="guide-icon-variant"]')
    const contact = examples.get('[aria-labelledby="guide-icon-contact"]')
    const address = contact.get('button[aria-label="Скопировать адрес заявки"]')
    const phone = contact.get('button[aria-label="Скопировать телефон заявки"]')
    const duplicate = variant.get('button')
    for (const button of [address, phone, duplicate]) {
      expect(button.attributes('type')).toBe('button')
      expect(button.classes()).toContain('kitlane-button--compact')
      const icon = button.get('svg[aria-hidden="true"]')
      expect(icon.classes()).toContain('lucide-copy')
      expect(icon.attributes('focusable')).toBe('false')
    }

    expect(duplicate.text()).toBe('Создать копию варианта')
    await duplicate.trigger('click')
    expect(variant.get('[aria-live="polite"]').text()).toContain('Новых тестовых вариантов: 1')
    await address.trigger('click')
    expect(contact.get('[aria-live="polite"]').text()).toContain('ул. Демонстрационная, 1')
    await phone.trigger('click')
    expect(contact.get('[aria-live="polite"]').text()).toContain('+375 00 000-00-00')
    expect(contact.get('[aria-live="polite"]').text()).toContain('буфер не меняется')
    expect(variant.get('[aria-live="polite"]').text()).toContain('Новых тестовых вариантов: 1')

    const remove = examples.findAll('button').find(button => button.text() === 'Убрать из коллекции')!
    const removeLine = examples.findAll('button').find(button => button.text() === 'Удалить позицию предложения')!
    const archive = examples.findAll('button').find(button => button.text() === 'Перенести вариант в архив')!
    expect(remove.get('svg').classes()).toContain('lucide-trash-2')
    expect(removeLine.get('svg').classes()).toContain('lucide-trash-2')
    expect(archive.get('svg').classes()).toContain('lucide-archive')
    await remove.trigger('click')
    expect(examples.text()).toContain('В каталоге остался')
    expect(examples.text()).toContain('позиция есть в предложении')
    await removeLine.trigger('click')
    expect(examples.text()).toContain('Строка убрана из тестового предложения. Товар в каталоге не изменён.')
    expect(examples.text()).toContain('вариант в активном списке')
    await archive.trigger('click')
    expect(examples.text()).toContain('Запись сохранена в архиве')
    for (const label of ['Добавить позицию', 'Редактировать позицию', 'Применить изменения']) {
      expect(examples.get('button[aria-label="' + label + '"]').get('svg').attributes('aria-hidden')).toBe('true')
    }
  })

  it('uses a named disclosure with native actions and restores focus on Escape or action', async () => {
    const guide = mount(DesignGuide, { attachTo: document.body })
    try {
      const area = guide.get('section[aria-labelledby="icons"]')
      const toggle = area.get<HTMLButtonElement>('button[aria-controls="guide-icon-disclosure"]')
      const group = area.get('#guide-icon-disclosure')
      expect(toggle.attributes('aria-expanded')).toBe('false')
      expect(group.attributes('role')).toBe('group')
      expect(group.isVisible()).toBe(false)
      toggle.element.focus()
      await toggle.trigger('click')
      expect(toggle.attributes('aria-expanded')).toBe('true')
      expect(document.activeElement).toBe(toggle.element)
      expect(group.isVisible()).toBe(true)
      const actions = group.findAll<HTMLButtonElement>('button')
      expect(actions).toHaveLength(2)
      actions[0]!.element.focus()
      await actions[0]!.trigger('keydown', { key: 'Escape' })
      expect(toggle.attributes('aria-expanded')).toBe('false')
      expect(document.activeElement).toBe(toggle.element)

      await toggle.trigger('click')
      await actions[0]!.trigger('click')
      expect(toggle.attributes('aria-expanded')).toBe('false')
      expect(document.activeElement).toBe(toggle.element)
      expect(area.text()).toContain('создан новый вариант. Исходный сохранён')
      expect(area.find('[role="menu"]').exists()).toBe(false)
    } finally { guide.unmount() }
  })
})
