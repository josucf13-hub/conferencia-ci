import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { dia } from '../src/data';
import { rotaDa } from '../src/pecas';

// Formato de rota.emissor.notas.listar e da_nota (rota/emissor/test_notas.py). A lista é do mês; os arquivos ficam na tela da Nota. Os arquivos vêm de emissao.baixar,
// notas.baixar_evento e notas.zip_do_mes; erro do Frappe é um JSON com _server_messages.
const cte = { tipo: 'CT-e', situacao: 'Autorizado', chave: '5226'.padEnd(44, '1'), numero: 1 };
const mdfe = { tipo: 'MDF-e', situacao: 'Encerrado', chave: '5226'.padEnd(44, '2'), numero: 1 };
const nota = {
  name: 'NOTA-1', situacao: 'Encerrada', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia', trava_legal: 0,
  guardar_ate: '2032-12-31', documentos: [cte, mdfe],
  eventos: [{ name: 'ev1', descricao: 'Encerrar', tipo_evento: '110112', chave: mdfe.chave, sequencia: 1 }],
};

type Chamada = { url: string; corpo?: Record<string, unknown> };
let chamadas: Chamada[] = [];
let compartilhados: File[] = [];

function servidor(arquivo: { ok: boolean; corpo: unknown }, trava?: unknown) {
  chamadas = [];
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const json = (message: unknown) => ({ ok: true, json: async () => ({ message }) });
    if (url.includes('notas.listar')) {
      const q = new URL(url, 'https://app.test').searchParams;
      const uma = { ...nota, valor_frete: 1500, remetente: 'Fábrica Lima', criada: '2026-12-14 10:00:00' };
      const achadas = q.get('busca') === 'Campinas' ? 0 : 35;
      const inicio = Number(q.get('inicio') ?? 0);
      const notas = Array.from({ length: Math.max(Math.min(achadas - inicio, 30), 0) }, (_, i) => ({ ...uma, name: `NOTA-${inicio + i + 1}` }));
      return json({ notas, quantas: 35, autorizadas: 35, valor_autorizado: 52500, achadas, por_situacao: { autorizadas: 0, rascunhos: 0, recusadas: 0, encerradas: 35, canceladas: 0 } });
    }
    if (url.includes('notas.da_nota')) return json(nota);
    if (url.includes('emissao.ler')) return json({ ...nota, participantes: [], nfes: [], pendencias: [] });
    if (url.includes('notas.trava_legal')) return json(trava);
    if (url.includes('baixar') || url.includes('zip_do_mes'))
      return { ok: arquivo.ok, json: async () => arquivo.corpo, blob: async () => new Blob([String(arquivo.corpo)]) };
    return json([]);
  }) as unknown as typeof fetch;
}
const urlDe = (trecho: string) => chamadas.filter((c) => c.url.includes(trecho)).map((c) => c.url);

beforeEach(() => {
  compartilhados = [];
  Object.assign(globalThis.navigator, {
    canShare: () => true,
    share: jest.fn(async ({ files }: { files: File[] }) => void compartilhados.push(...files)),
  });
});

it('compartilha o DACTE e o XML com protocolo pela folha do aparelho', async () => {
  servidor({ ok: true, corpo: '%PDF' });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'PDF do frete' }));
  await waitFor(() => expect(compartilhados).toHaveLength(1));
  expect(compartilhados[0].name).toBe(`DACTE-${cte.chave}.pdf`);
  expect(compartilhados[0].type).toBe('application/pdf');
  expect(urlDe('baixar')).toEqual(['/api/method/rota.emissor.emissao.baixar?nota=NOTA-1&tipo=CT-e']);

  await fireEvent.press(screen.getByRole('button', { name: 'XML do encerramento' }));
  await waitFor(() => expect(compartilhados).toHaveLength(2));
  expect(compartilhados[1].name).toBe(`procEvento-110112-${mdfe.chave}-1.xml`);
  expect(urlDe('baixar_evento')).toEqual(['/api/method/rota.emissor.notas.baixar_evento?nota=NOTA-1&evento=ev1']);
  expect(screen.getByText('Os XML ficam guardados até 31/12/2032.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'PDF da viagem' })).toBeNull(); // encerrado: só o XML

  await fireEvent.press(screen.getByRole('button', { name: 'XML da viagem' }));
  await waitFor(() => expect(compartilhados).toHaveLength(3));
  expect(compartilhados[2].name).toBe(`MDFe-${mdfe.chave}.xml`);
  expect(urlDe('emissao.baixar').pop()).toBe(`/api/method/rota.emissor.emissao.baixar?nota=NOTA-1&tipo=MDF-e&formato=xml&chave=${mdfe.chave}`);
});

describe('na virada do mês, a tela abre no mês do aparelho', () => {
  afterEach(() => jest.useRealTimers());

  it.each([
    ['às 21h30 do último dia ainda é dezembro', '2026-12-31T21:30:00-03:00', '2026-12', 'Dezembro de 2026'],
    ['à 0h30 do dia 1º já é janeiro', '2027-01-01T00:30:00-03:00', '2027-01', 'Janeiro de 2027'],
  ])('%s', async (_, agora, mes, nome) => {
    jest.useFakeTimers({ now: new Date(agora) });
    servidor({ ok: true, corpo: '' });
    await renderRouter('./src/app', { initialUrl: '/notas' });

    expect(await screen.findByText(nome)).toBeTruthy();
    expect(urlDe('notas.listar')).toEqual([`/api/method/rota.emissor.notas.listar?mes=${mes}`]);
  });
});

it('com mais de 30 no mês, a conta e a soma são do servidor e o resto vem em Ver mais', async () => {
  servidor({ ok: true, corpo: '' });
  await renderRouter('./src/app', { initialUrl: '/notas' });

  const mes = dia().slice(0, 7);
  expect(await screen.findAllByRole('link', { name: 'Goiânia para Uberlândia: Encerrada. R$ 1.500,00. Fábrica Lima, 14/12' })).toHaveLength(30);
  expect(urlDe('notas.listar')).toEqual([`/api/method/rota.emissor.notas.listar?mes=${mes}`]);
  expect(screen.getByText('35 notas, 35 autorizadas: R$ 52.500,00')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Ver mais 5' }));
  await waitFor(() => expect(screen.getAllByRole('link', { name: /Goiânia para Uberlândia/ })).toHaveLength(35));
  expect(urlDe('notas.listar').pop()).toContain('inicio=30');
  expect(screen.queryByRole('button', { name: /Ver mais/ })).toBeNull();

  // A busca vai ao servidor: a Nota pode ser uma das que ainda não vieram.
  await fireEvent.changeText(screen.getByLabelText('Procurar'), 'Campinas');
  expect(await screen.findByText('Nenhuma nota com essa busca.')).toBeTruthy();
  expect(urlDe('notas.listar').pop()).toContain('busca=Campinas');

  await fireEvent.press(screen.getByRole('button', { name: 'Mês anterior' }));
  await waitFor(() => expect(urlDe('notas.listar').pop()).not.toContain(mes));
});

it('ZIP do mês sem nota mostra o aviso do servidor', async () => {
  const mes = dia().slice(0, 7);
  const erro = JSON.stringify([JSON.stringify({ message: `Nenhum documento autorizado em ${mes}.` })]);
  servidor({ ok: false, corpo: { _server_messages: erro } });
  await renderRouter('./src/app', { initialUrl: '/notas' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Baixar o mês para o contador' }));

  expect(await screen.findByText(`Nenhum documento autorizado em ${mes}.`)).toBeTruthy();
  expect(urlDe('zip_do_mes')).toEqual([`/api/method/rota.emissor.notas.zip_do_mes?mes=${mes}`]);
  expect(compartilhados).toHaveLength(0);
});

it('guardar por mais tempo explica antes do campo, deixa desistir, mostra o processo e pergunta antes de tirar', async () => {
  servidor({ ok: true, corpo: '' }, { ...nota, trava_legal: 1, guardar_ate: null, processo: 'Auto de infração 123', guardar_ate_sem_trava: '2032-12-31' });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  const abrir = async () => fireEvent.press(await screen.findByRole('button', { name: 'Guardar por mais tempo' }));
  const doServidor = () => chamadas.filter((c) => c.url.includes('trava_legal')).map((c) => c.corpo);

  await abrir();
  expect(screen.getByText(/^Use só se esta nota está num processo/)).toBeTruthy();
  expect(screen.getByText('Número do processo ou nome do órgão')).toBeTruthy(); // o rótulo à vista, e não só para quem ouve
  await fireEvent.press(screen.getByRole('button', { name: 'Voltar' }));
  expect(screen.queryByLabelText('Número do processo ou nome do órgão')).toBeNull();
  expect(doServidor()).toEqual([]);

  await abrir();
  await fireEvent.changeText(screen.getByLabelText('Número do processo ou nome do órgão'), 'Auto de infração 123');
  await fireEvent.press(screen.getByRole('button', { name: 'Guardar até o processo acabar' }));
  expect(await screen.findByText('Guardados até o processo acabar')).toBeTruthy();
  expect(screen.getByText('Auto de infração 123')).toBeTruthy();
  expect(doServidor()).toEqual([{ nota: 'NOTA-1', marcar: 1, motivo: 'Auto de infração 123' }]);

  await fireEvent.press(screen.getByRole('button', { name: 'O processo acabou' }));
  expect(screen.getByText('O processo acabou? Os arquivos ficam guardados até 31/12/2032.')).toBeTruthy();
  expect(doServidor()).toHaveLength(1); // o primeiro toque só pergunta
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, confirmar' }));
  await waitFor(() => expect(doServidor()[1]).toEqual({ nota: 'NOTA-1', marcar: 0, motivo: '' }));
});

it('na lista, o subcontratado que terminou no CT-e não é igual a quem ainda espera o MDF-e', async () => {
  const so = { ...nota, situacao: 'Só CT-e autorizado', documentos: [cte] };
  const notas = [{ ...so, name: 'A' }, { ...so, name: 'B', mdfe_dela: 'falta' }, { ...so, name: 'C', mdfe_dela: 'guardado' }, { ...so, name: 'D', situacao: 'Emitindo', evento_pedido: 'Encerrar' }];
  servidor({ ok: true, corpo: '' });
  const daLista = globalThis.fetch;
  globalThis.fetch = jest.fn(async (url: string, init?: RequestInit) =>
    url.includes('notas.listar') ? { ok: true, json: async () => ({ message: { notas, quantas: 3, autorizadas: 0, valor_autorizado: 0, achadas: 3, por_situacao: { autorizadas: 0, rascunhos: 0, recusadas: 0, encerradas: 0, canceladas: 0 } } }) } : daLista(url, init)) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/notas' });

  expect(await screen.findByText('Só CT-e autorizado')).toBeTruthy();
  expect(screen.getByText('Falta guardar o MDF-e')).toBeTruthy();
  expect(screen.getByText('CT-e autorizado')).toBeTruthy();
  expect(screen.getByText('Encerrando')).toBeTruthy();
  expect(screen.getByLabelText(/: Encerrando/)).toBeTruthy(); // quem ouve a tela também
  expect(screen.queryByLabelText(/: Emitindo/)).toBeNull();
});

it('com várias entregas, cada botão diz de qual é e manda o CT-e dela, e não o mais novo', async () => {
  const um = { ...cte, grupo: '1' };
  const dois = { ...cte, chave: '5227'.padEnd(44, '3'), numero: 2, grupo: '2' };
  const viagens = ['MG', 'RJ/1', 'RJ/2'].map((grupo, i) => ({ ...mdfe, situacao: 'Autorizado', chave: '5228'.padEnd(44, String(i)), grupo }));
  servidor({ ok: true, corpo: '%PDF' });
  const antes = globalThis.fetch;
  globalThis.fetch = (async (url: string, init?: RequestInit) =>
    url.includes('notas.da_nota') ? { json: async () => ({ message: { ...nota, documentos: [um, dois, ...viagens], eventos: [] } }) } : antes(url, init)) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  await fireEvent.press(await screen.findByRole('button', { name: 'PDF do frete da entrega 1' }));
  await waitFor(() => expect(compartilhados).toHaveLength(1));
  await fireEvent.press(screen.getByRole('button', { name: 'PDF do frete da entrega 2' }));
  await waitFor(() => expect(compartilhados).toHaveLength(2));
  expect(urlDe('emissao.baixar').map((url) => url.split('&chave=')[1])).toEqual([um.chave, dois.chave]);
  expect(screen.getByRole('button', { name: 'XML do frete da entrega 1' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'XML do frete da entrega 2' })).toBeTruthy();
  for (const qual of ['de MG', 'de RJ, coleta 1', 'de RJ, coleta 2']) {
    expect(screen.getByRole('button', { name: `PDF da viagem ${qual}` })).toBeTruthy();
    expect(screen.getByRole('button', { name: `XML da viagem ${qual}` })).toBeTruthy();
  }
});

it('o trajeto sem cidade diz o que falta, em vez de um ponto de interrogação', () => {
  expect(rotaDa(nota)).toBe('Goiânia para Uberlândia');
  expect(rotaDa({ origem_municipio: 'Goiânia' })).toBe('De Goiânia, sem destino');
  expect(rotaDa({ destino_municipio: 'Uberlândia' })).toBe('Para Uberlândia, sem origem');
  expect(rotaDa({})).toBe('Sem origem nem destino');
});
