import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { useState } from 'react';
import { Text } from 'react-native';

import { CampoBanco, CampoNcm, esquecerBancos } from '../src/lista-oficial';

const BANCOS = [['001', 'Banco do Brasil S.A.'], ['104', 'CAIXA ECONOMICA FEDERAL'], ['260', 'NU PAGAMENTOS S.A.']];
const SOJA = { codigo: '12019000', descricao: 'Soja, mesmo triturada > Outras' };
let pedidos: string[];
let semRede: boolean;

beforeEach(() => {
  jest.useFakeTimers();
  esquecerBancos();
  pedidos = [];
  semRede = false;
  globalThis.fetch = jest.fn(async (url: string) => {
    if (semRede) throw new TypeError('Failed to fetch');
    pedidos.push(decodeURIComponent(url.split('listas.')[1]));
    const message = url.includes('bancos') ? BANCOS : /soja|12019000/i.test(url) ? [SOJA] : [];
    return { ok: true, json: async () => ({ message }) };
  }) as unknown as typeof fetch;
});
afterEach(() => jest.useRealTimers());
const esperar = () => act(async () => { await jest.advanceTimersByTimeAsync(400); });

function Tela({ Qual, inicial = '', ...resto }: { Qual: typeof CampoBanco | typeof CampoNcm; inicial?: string; produto?: string }) {
  const [valor, setValor] = useState(inicial);
  return (
    <>
      <Qual rotulo="Resposta" valor={valor} mudar={setValor} {...resto} />
      <Text>{`guardado: ${valor}`}</Text>
    </>
  );
}

it('o banco se acha pelo nome, sem acento, e se guarda o código', async () => {
  await render(<Tela Qual={CampoBanco} />);
  await fireEvent.changeText(screen.getByLabelText('Resposta'), 'econômica');
  await esperar();
  await fireEvent.press(screen.getByRole('button', { name: '104 CAIXA ECONOMICA FEDERAL' }));
  expect(screen.getByText('guardado: 104')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Resposta: 104 CAIXA ECONOMICA FEDERAL. Trocar' })).toBeTruthy();
});

it('quem sabe o número digita, com ou sem internet', async () => {
  semRede = true;
  await render(<Tela Qual={CampoBanco} />);
  await fireEvent.changeText(screen.getByLabelText('Resposta'), '260');
  await esperar();
  expect(screen.getByText('guardado: 260')).toBeTruthy();
  await fireEvent(screen.getByLabelText('Resposta'), 'blur');
  await esperar();
  expect(screen.getByRole('button', { name: 'Resposta: 260. Trocar' })).toBeTruthy();
});

it('texto que não é da lista não se guarda e a tela diz', async () => {
  await render(<Tela Qual={CampoBanco} inicial="001" />);
  await esperar();
  await fireEvent.press(screen.getByRole('button', { name: 'Resposta: 001 Banco do Brasil S.A.. Trocar' }));
  await fireEvent.changeText(screen.getByLabelText('Resposta'), 'banco da esquina');
  await esperar();
  expect(screen.getByText('guardado: ')).toBeTruthy();
  await fireEvent(screen.getByLabelText('Resposta'), 'blur');
  await esperar();
  expect(screen.getByRole('alert')).toHaveTextContent('Não achamos. Digite o nome do banco ou os 3 números.');
});

it('o NCM se busca por palavra no servidor, uma vez só depois que a pessoa para de digitar', async () => {
  await render(<Tela Qual={CampoNcm} />);
  for (const texto of ['so', 'soj', 'soja']) await fireEvent.changeText(screen.getByLabelText('Resposta'), texto);
  await esperar();
  expect(pedidos).toEqual(['buscar_ncm?texto=soja']);
  await fireEvent.press(screen.getByRole('button', { name: '12019000 Soja, mesmo triturada > Outras' }));
  expect(screen.getByText('guardado: 12019000')).toBeTruthy();
});

it('o NCM vazio oferece os do produto da carga, e nada se marca sozinho', async () => {
  await render(<Tela Qual={CampoNcm} produto="SOJA EM GRAOS" />);
  await esperar();
  expect(pedidos).toEqual(['buscar_ncm?texto=SOJA EM GRAOS']);
  expect(screen.getByRole('button', { name: '12019000 Soja, mesmo triturada > Outras' })).toBeTruthy();
  expect(screen.getByText('guardado: ')).toBeTruthy();
});

it('sem código que sirva, o NCM diz o que digitar em vez de oferecer outro produto', async () => {
  await render(<Tela Qual={CampoNcm} produto="RACAO PARA GADO" />);
  await esperar();
  expect(screen.getByText('Não achamos. Digite o nome da carga ou os 8 números.')).toBeTruthy();
  expect(screen.queryByRole('alert')).toBeNull(); // ela ainda não errou nada
});
