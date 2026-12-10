import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import GuideProposalActionsSection from '../src/design-guide/GuideProposalActionsSection.vue'
import OrderProposalToolbar from '../src/components/orders/OrderProposalToolbar.vue'

it('demonstrates the real proposal lifecycle without an API or a fake document send', async () => {
  const guide = mount(GuideProposalActionsSection)
  let toolbar = guide.getComponent(OrderProposalToolbar)
  const click = async (text: string) => {
    const button = guide.findAll('button').find(item => item.text() === text)
    expect(button, text).toBeDefined()
    await button!.trigger('click')
  }
  await click('Завершить подготовку')
  expect(toolbar.props('proposals')[0].status).toBe('ready_to_send')
  await click('Перейти к документам')
  expect(toolbar.props('proposals')[0].status).toBe('ready_to_send')
  expect(guide.get('[role="status"]').text()).toContain('раздел документов')
  await toolbar.get('[aria-label="Действия с предложением"]').trigger('click')
  await click('Отметить отправленным')
  await click('Зафиксировать ответ')
  await click('Отклонено')
  expect(toolbar.props('proposals')[0].status).toBe('rejected')
  await click('Подготовить новый вариант')
  expect(toolbar.props('proposals')).toHaveLength(3)
  expect(toolbar.props('proposals')[0].status).toBe('rejected')
  await click('Сбросить пример панели')
  toolbar = guide.getComponent(OrderProposalToolbar)
  expect(toolbar.props('proposals')).toHaveLength(2)
  await guide.get('input[type="checkbox"]').setValue(true)
  expect(toolbar.get('button.kitlane-button--primary').attributes('disabled')).toBeDefined()
})

it('resets open responses and menus, and never applies a response to a different variant', async () => {
  const guide = mount(GuideProposalActionsSection)
  const toolbar = () => guide.getComponent(OrderProposalToolbar)
  const click = async (text: string) => {
    await guide.findAll('button').find(item => item.text() === text)!.trigger('click')
  }
  const openResponse = async () => {
    await click('Завершить подготовку')
    await toolbar().get('[aria-label="Действия с предложением"]').trigger('click')
    await click('Отметить отправленным')
    await click('Зафиксировать ответ')
  }
  await openResponse()
  await click('Сбросить пример панели')
  expect(guide.text()).not.toContain('Как ответил клиент?')
  expect(toolbar().props('proposals')[0].status).toBe('draft')
  await openResponse()
  // Choose the existing alternate through its actual native card button.
  await toolbar().findAll('button').find(item => item.text().includes('Альтернативный вариант'))!.trigger('click')
  expect(guide.text()).not.toContain('Как ответил клиент?')
  expect(toolbar().props('proposals').map(item => item.status)).toEqual(['sent', 'draft'])
  await toolbar().findAll('button').find(item => item.text().includes('Основной вариант для'))!.trigger('click')
  expect(guide.text()).not.toContain('Как ответил клиент?')
  await click('Зафиксировать ответ')
  await click('Принято')
  expect(toolbar().props('proposals').map(item => item.status)).toEqual(['approved', 'draft'])
  await click('Сбросить пример панели')
  await toolbar().get('[aria-label="Действия с предложением"]').trigger('click')
  await click('Сбросить пример панели')
  expect(toolbar().get('[aria-label="Действия с предложением"]').attributes('aria-expanded')).toBe('false')
})
