import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';

import { guardarNota } from '../../src/guardadas';
import type { Nota } from '../../src/nota/comum';
import { celular, servidor } from './celular';

// Parado numa fiscalização sem sinal: a lista, a Nota com o QR e os PDF abrem no app instalado (história 102 da spec #51).
const doc = (tipo: string, situacao: string, chave: string, numero: number) => ({ tipo, situacao, chave, qrcode: `https://qr.exemplo/${chave}`, numero, autorizado_em: '2026-12-26 10:00:00' });
const nota = (mais: object = {}) => ({
  name: 'NOTA-1', creation: '2026-12-26 10:00:00', situacao: 'Autorizada', valor_frete: 1500, placa: 'DEM1A01', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia',
  participantes: [{ papel: 'Remetente', nome: 'REMETENTE FICTICIO' }], pendencias: [], nfes: [], eventos: [], reboques: [], avisos: [],
  documentos: [doc('CT-e', 'Autorizado', 'C1', 7), doc('MDF-e', 'Autorizado', 'M1', 8)], ...mais,
}) as unknown as Nota;
const aberto = () => Buffer.from(celular.arquivos.get(celular.visualizar.mock.lastCall![0])!).toString();

const semSinalCom = async (n: Nota) => {
  celular.cofre.set('sessao', JSON.stringify({ acesso: 'a', renovacao: 'r', vence: Date.now() + 3_600_000 }));
  celular.cofre.set('inicio', JSON.stringify({ marca: null, frete: false }));
  servidor(({ url }) => ({ bytes: new Uint8Array(Buffer.from(`%PDF ${url}`)) }));
  await guardarNota(n);
  servidor(() => new Error('fetch failed'));
};

it.each(['/notas', '/inicio'])('sem sinal, %s mostra as guardadas', async (tela) => {
  await semSinalCom(nota());
  await renderRouter('./src/app', { initialUrl: tela });
  expect(await screen.findByText('Guardadas neste aparelho')).toBeTruthy();
});

it('sem sinal, a Nota abre com o QR e os PDF', async () => {
  await semSinalCom(nota());
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText('QR do MDF-e, da viagem')).toBeTruthy();
  await act(async () => fireEvent.press(screen.getByRole('button', { name: 'Abrir o PDF' })));
  expect(aberto()).toContain('tipo=MDF-e');

  expect(await screen.findByText('Sem internet, só abrem os PDF guardados neste aparelho.')).toBeTruthy();
  await act(async () => fireEvent.press(screen.getByText('Abrir DACTE')));
  expect(aberto()).toContain('tipo=CT-e');
});

it('a encerrada não mostra QR, o DACTE dela ainda abre, e o que precisa de internet diz isso', async () => {
  await semSinalCom(nota({ situacao: 'Encerrada', documentos: [doc('CT-e', 'Autorizado', 'C1', 7), doc('MDF-e', 'Encerrado', 'M1', 8)] }));
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  const dacte = await screen.findByText('Abrir DACTE');
  await act(async () => fireEvent.press(dacte));
  expect(aberto()).toContain('tipo=CT-e');
  expect(screen.queryByText('Abrir DAMDFE')).toBeNull();
  expect(screen.queryByText('QR do MDF-e, da viagem')).toBeNull();

  const aviso = 'Sem conexão. Confira a internet e tente de novo.';
  const antes = screen.queryAllByText(aviso).length;
  await act(async () => fireEvent.press(screen.getByRole('button', { name: 'Criar outra igual' })));
  expect(screen.getAllByText(aviso)).toHaveLength(antes + 1);
});
