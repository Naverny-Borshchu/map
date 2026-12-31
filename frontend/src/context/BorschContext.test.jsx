import { act, render, screen } from '@testing-library/react';
import { BorschProvider, useBorsch } from './BorschContext';
import { borschAPI } from '../api';

jest.mock('../api', () => ({ borschAPI: { getAll: jest.fn() } }));

const Probe = () => {
  const { loading, loadFailed } = useBorsch();
  return <p>{loading ? 'loading' : `failed:${loadFailed}`}</p>;
};

beforeEach(() => {
  localStorage.clear();
  jest.spyOn(console, 'error').mockImplementation(() => {});
});
afterEach(() => jest.restoreAllMocks());

test('збій API видно, а наступне вдале завантаження його знімає', async () => {
  borschAPI.getAll.mockRejectedValueOnce(new Error('429'));
  render(<BorschProvider><Probe /></BorschProvider>);
  expect(await screen.findByText('failed:true')).toBeInTheDocument();

  borschAPI.getAll.mockResolvedValueOnce([]);
  act(() => { window.dispatchEvent(new Event('borschDataUpdated')); });
  expect(await screen.findByText('failed:false')).toBeInTheDocument();
});
