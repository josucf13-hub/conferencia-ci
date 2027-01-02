import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { useEffect } from 'react';

import { useFormulario } from '../../src/nota/formulario';
import { NaoLidos } from '../../src/nota/nao-lidos';
import { marcarSinal } from '../../src/sinal';
import { servidor } from './celular';

// O que a foto não deixou ler com segurança (#99): a tela diz em palavras o que falta e, com sinal, oferece a foto.
const CHAVE = '35261211222333000181550010000012341876543218';
const FOTO = { tipo: 'image/jpeg', corpo: new Uint8Array([1]) as BodyInit, uri: 'file:///cache/foto.jpg' };
const base = {
  chave: CHAVE, remetente: { nome: 'ARMAZEM LTDA', documento: '11222333000181' }, destinatario: { nome: 'MERCADO LTDA' }, transportador: {}, itens: [],
  conferencia: { chave: CHAVE, erro: null }, sugestao: { subcontratacao: false, toma: '0', motivo: 'quem paga é o remetente.' },
};
const doCelular = { ...base, origem: 'aparelho' as const, produto: null, peso: 512.5, nao_lidos: ['produto', 'destinatario.documento'], fotoLocal: FOTO };
const doServidor = { ...base, origem: 'ocr' as const, produto: 'ARROZ TIPO 3', peso: 600, foto: 'F-1', destinatario: { nome: 'MERCADO LTDA', documento: '44555666000181' } };

let tela: ReturnType<typeof useFormulario>;
function Tela() {
  const f = useFormulario();
  tela = f;
  useEffect(() => {
    f.preencher(doCelular as never);
  }, []);
  return <NaoLidos f={f} agir={(acao) => acao() as never} />;
}

beforeEach(() => marcarSinal(true));

it('diz em palavras o que falta preencher e marca cada campo', async () => {
  await render(<Tela />);
  expect(await screen.findByText(/Falta preencher: o produto, o CPF ou CNPJ de quem recebe/)).toBeTruthy();
  await waitFor(() => expect(tela.erros.produto).toMatch(/Preencha/));
  expect(tela.erros['destinatario.documento']).toMatch(/Preencha/);
});

it('com sinal, oferece a foto, e o que a pessoa digitou não é trocado pela leitura do servidor', async () => {
  const pedidos = servidor((p) => ({ json: { message: p.url.endsWith('pedir_envio') ? { foto: 'F-1', url: 'https://o.exemplo/p', metodo: 'PUT', cabecalhos: {} } : p.url === 'https://o.exemplo/p' ? {} : doServidor } }));
  await render(<Tela />);
  await act(async () => tela.setCampos((c) => ({ ...c, peso: '999' }))); // a pessoa digita depois da primeira leitura
  const botao = await screen.findByRole('button', { name: 'Enviar a foto para o servidor ler' });
  expect(screen.getByText(/Só vai se você tocar/)).toBeTruthy();
  expect(pedidos.filter((p) => /ocr|o\.exemplo/.test(p.url))).toHaveLength(0); // a foto não saiu antes do toque
  await act(async () => fireEvent.press(botao));
  await waitFor(() => expect(tela.campos.produto).toBe('ARROZ TIPO 3'));
  expect(tela.campos.peso).toBe('999'); // digitado antes: fica
  expect(tela.destinatario.documento).toBe('44555666000181');
});

it('sem sinal, nada é oferecido que dependa do servidor', async () => {
  servidor(() => new Error('fetch failed'));
  marcarSinal(false);
  await render(<Tela />);
  expect(await screen.findByText(/Falta preencher: o produto/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Enviar a foto para o servidor ler' })).toBeNull();
});
