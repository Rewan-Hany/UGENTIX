"""One decision per page state: the options a reply already carries are used before paying for another call."""
import unittest

from ai_engine.agents.base import BaseAgent
from ai_engine.llm.decider import Decision, StepReply
from ai_engine.models import Observation


def bare_agent():
    agent = BaseAgent.__new__(BaseAgent)          # no browser, no context: only the plan logic is under test
    agent.plan_reuse = True
    agent.decider = None
    agent._plan_key = None
    agent._plan = []
    return agent


def page(links=("Products", "Cart"), url="https://shop.example/"):
    return Observation(url=url, title="Shop", links=[{"i": i, "text": t, "name": t} for i, t in enumerate(links)])


class PlanReuseTests(unittest.TestCase):
    def test_the_other_options_from_one_reply_are_used_before_another_call(self):
        agent = bare_agent()
        first = Decision("click", target="Products")
        second = Decision("click", target="Cart")
        third = Decision("scroll")
        reply = StepReply([first, second, third], [], [], "look around")
        agent._keep_plan("state-1", reply, first)

        obs = page()
        self.assertIs(agent._take_from_plan("state-1", obs), second)
        self.assertIs(agent._take_from_plan("state-1", obs), third)
        self.assertIsNone(agent._take_from_plan("state-1", obs))   # the plan is spent: the next step asks again

    def test_a_different_page_state_throws_the_plan_away(self):
        agent = bare_agent()
        first, second = Decision("click", target="Products"), Decision("click", target="Cart")
        agent._keep_plan("state-1", StepReply([first, second], [], [], ""), first)
        self.assertIsNone(agent._take_from_plan("state-2", page()))

    def test_an_option_whose_element_left_the_page_is_not_used(self):
        agent = bare_agent()
        first, second = Decision("click", target="Products"), Decision("click", target="Checkout")
        agent._keep_plan("state-1", StepReply([first, second], [], [], ""), first)
        self.assertIsNone(agent._take_from_plan("state-1", page()))   # no Checkout link on this page any more

    def test_a_reply_with_one_option_keeps_no_plan(self):
        agent = bare_agent()
        only = Decision("click", target="Products")
        agent._keep_plan("state-1", StepReply([only], [], [], ""), only)
        self.assertIsNone(agent._take_from_plan("state-1", page()))

    def test_plan_reuse_can_be_turned_off(self):
        agent = bare_agent()
        agent.plan_reuse = False
        first, second = Decision("click", target="Products"), Decision("click", target="Cart")
        agent._keep_plan("state-1", StepReply([first, second], [], [], ""), first)
        self.assertIsNone(agent._take_from_plan("state-1", page()))


if __name__ == "__main__":
    unittest.main()
