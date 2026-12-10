import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import GuideProposalActionsSection from '../src/design-guide/GuideProposalActionsSection.vue'
import OrderProposalToolbar from '../src/components/orders/OrderProposalToolbar.vue'

it('demonstrates the real proposal lifecycle without an API or a fake document send', async () => {
  const guide = mount(GuideProposalActionsSection)
  const toolbar = guide.getComponent(OrderProposalToolbar)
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
  expect(toolbar.props('proposals')).toHaveLength(2)
  await guide.get('input[type="checkbox"]').setValue(true)
  expect(toolbar.get('button.kitlane-button--primary').attributes('disabled')).toBeDefined()
})
