// linkHandoffVisitor (NAV-249) with a project key, against a stand-in SDK:
// the visitor of the app's browser joins this one only while this one is
// anonymous, so an account signed in here is never re-pointed by a link.
const state = {};
jest.mock('posthog-js', () => ({
  init: jest.fn(),
  register: jest.fn(),
  capture: jest.fn(),
  alias: jest.fn(),
  get_property: jest.fn(),
  get_distinct_id: jest.fn(),
}));

let analytics;
let posthog;
beforeAll(() => {
  process.env.REACT_APP_POSTHOG_KEY = 'phc_test';
  jest.isolateModules(() => {
    analytics = require('./analytics');
    posthog = require('posthog-js');
  });
  analytics.initAnalytics();
});
afterAll(() => { delete process.env.REACT_APP_POSTHOG_KEY; });
// CRA resets mock implementations before every test
beforeEach(() => {
  posthog.get_property.mockImplementation((key) => state[key]);
  posthog.get_distinct_id.mockImplementation(() => state.distinct_id);
  state.$user_state = 'anonymous';
  state.distinct_id = '019b-safari-0000';
});

const THREADS_ID = '019b1a2c-7d4e-7f00-8a11-0123456789ab';

it('joins an anonymous browser to the visitor the link came from', () => {
  expect(analytics.linkHandoffVisitor(THREADS_ID)).toBe(true);
  expect(posthog.alias).toHaveBeenCalledWith(THREADS_ID);
});

it('leaves a signed-in browser as it is', () => {
  state.$user_state = 'identified';
  expect(analytics.linkHandoffVisitor(THREADS_ID)).toBe(false);
  expect(posthog.alias).not.toHaveBeenCalled();
});

it('does nothing for its own id or for none', () => {
  state.distinct_id = THREADS_ID;
  expect(analytics.linkHandoffVisitor(THREADS_ID)).toBe(false);
  expect(analytics.linkHandoffVisitor(undefined)).toBe(false);
  expect(posthog.alias).not.toHaveBeenCalled();
});

it('gives the id of this browser for the link', () => {
  expect(analytics.distinctId()).toBe('019b-safari-0000');
});
