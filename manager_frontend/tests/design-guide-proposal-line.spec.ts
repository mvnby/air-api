import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import DesignGuide from '../src/design-guide/DesignGuide.vue'
import OrderLineEditorActions from '../src/components/orders/OrderLineEditorActions.vue'

describe('Proposal line design guide example', () => {
  it('documents the shared action block independently of Selection', () => {
    const guide = mount(DesignGuide)
    expect(guide.get('a[href="#proposal-line"]').text()).toBe('Строка предложения')
    expect(guide.get('a[href="#selection"]').exists()).toBe(true)
    const section = guide.get('section[aria-labelledby="proposal-line"]')
    expect(section.findAllComponents(OrderLineEditorActions).map(actions => actions.props('inFlow'))).toEqual([true, true])
    expect(section.get('label[for="proposal-product-name"]').text()).toBe('Наименование')
  })

  it('validates, applies, cancels and resets only the current synthetic line', async () => {
    const guide = mount(DesignGuide, { attachTo: document.body })
    try {
      const field = guide.get<HTMLInputElement>('#proposal-service-name')
      const row = guide.get('article[aria-labelledby="proposal-service-heading"]')
      const buttons = row.findAll('form button')
      const remove = buttons[0]!
      const cancel = buttons[1]!
      const apply = buttons[2]!
      await field.setValue('')
      await apply.trigger('click')
      expect(field.attributes('aria-invalid')).toBe('true')
      expect(field.attributes('aria-describedby')).toBe('proposal-service-name-error')
      expect(document.activeElement).toBe(field.element)
      await field.setValue('Доставка')
      await apply.trigger('click')
      expect(row.text()).toContain('Результат примера: Доставка')
      await field.setValue('Черновик')
      await cancel.trigger('click')
      expect(field.element.value).toBe('Доставка')
      await remove.trigger('click')
      expect(row.find('form').exists()).toBe(false)
      expect(guide.get<HTMLInputElement>('#proposal-product-name').element.value).toBe('Кондиционер 3,5 кВт')
      const reset = row.get('#proposal-service-reset')
      expect(document.activeElement?.id).toBe("proposal-service-add")
      await reset.trigger('click')
      expect(guide.get<HTMLInputElement>('#proposal-service-name').element.value).toBe('Стандартный монтаж')
      expect(document.activeElement?.id).toBe('proposal-service-name')
    } finally { guide.unmount() }
  })
  it('adds only a local product line with a whole price and keeps an abandoned add empty', async () => {
    const guide = mount(DesignGuide, { attachTo: document.body })
    try {
      const row = guide.get('article[aria-labelledby="proposal-product-heading"]')
      await row.get('button[aria-label="Удалить строку: товар"]').trigger('click')
      await row.get('#proposal-product-add').trigger('click')
      const actions = row.getComponent(OrderLineEditorActions)
      expect(actions.props('add')).toBe(true)
      expect(actions.find('button[aria-label]').exists()).toBe(false)
      expect(document.activeElement?.id).toBe('proposal-product-name')
      await actions.findAll('button')[0]!.trigger('click')
      expect(row.find('form').exists()).toBe(false)
      expect(document.activeElement?.id).toBe('proposal-product-add')
      await row.get('#proposal-product-add').trigger('click')
      await row.get('#proposal-product-name').setValue('Демо')
      const price = row.get<HTMLInputElement>('#proposal-product-price')
      expect(price.attributes('inputmode')).toBe('numeric')
      await price.setValue('1200,50')
      await row.get('.kitlane-button--primary').trigger('click')
      expect(price.attributes('aria-invalid')).toBe('true')
      expect(row.get('#proposal-product-price-hint').text()).toContain('целое число от 0')
      expect(document.activeElement).toBe(price.element)
      await price.setValue('1200')
      await row.get('.kitlane-button--primary').trigger('click')
      expect(row.text()).toContain('1200 BYN за шт.')
      expect(row.getComponent(OrderLineEditorActions).props('add')).toBe(false)
      await price.setValue('12')
      await row.getComponent(OrderLineEditorActions).findAll('button')[1]!.trigger('click')
      expect(price.element.value).toBe('1200')
      await price.setValue('0')
      await row.get('.kitlane-button--primary').trigger('click')
      expect(row.text()).toContain('· 0 BYN за шт.')
    } finally { guide.unmount() }
  })
  it('accepts kopecks on services but rejects excess decimal digits', async () => {
    const guide = mount(DesignGuide)
    const row = guide.get('article[aria-labelledby="proposal-service-heading"]')
    const price = row.get<HTMLInputElement>('#proposal-service-price')
    expect(price.attributes('inputmode')).toBe('decimal')
    await price.setValue('12,345')
    await row.get('.kitlane-button--primary').trigger('click')
    expect(price.attributes('aria-invalid')).toBe('true')
    expect(row.get('#proposal-service-price-hint').text()).toContain('до двух цифр после запятой или точки')
    for (const value of ['1200,50', '1200.50', '0']) {
      await price.setValue(value)
      await row.get('.kitlane-button--primary').trigger('click')
      expect(price.attributes('aria-invalid')).toBeUndefined()
      expect(row.text()).toContain(`· ${value} BYN за шт.`)
    }
    guide.unmount()
  })

})
