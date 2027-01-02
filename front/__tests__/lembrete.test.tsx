import { fireEvent, renderRouter, screen } from 'expo-router/testing-library';

// Lembrete de encerrar o MDF-e (#61): ligar e desligar em Eu, e na Empresa o aviso só do caminhão escolhido.
jest.mock('../src/aparelho', () => ({
  chavePublica: async () => 'CHAVE-PUBLICA-DESTE-APARELHO',
  assinatura: async (acao: string, referencia: string) => ({ 'X-Rota-Aparelho': `desafio.${acao}-${referencia}` }),
}));

// Formato de rota.nucleo.cadastro, rota.nucleo.empresa.minha e rota.emissor.eventos (rota/emissor/test_lembrete.py).
type Chamada = { url: string; corpo?: Record<string, unknown> };
const chamadas: Chamada[] = [];
function servidor(responder: (url: string) => unknown) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const resposta = responder(url) as Record<string, unknown> | undefined;
    // Quem não testa a prontidão responde como sem cadastro: o servidor sempre manda a lista do que falta.
    return { json: async () => ({ message: url.endsWith('posso_emitir') && !resposta?.falta ? null : resposta }) };
  }) as unknown as typeof fetch;
}

it('Eu mostra o lembrete ligado e desliga', async () => {
  servidor((url) => ({ caminhoneiro: { lembrete_mdfe: url.endsWith('mudar_lembrete') ? 0 : 1 } }));
  await renderRouter('./src/app', { initialUrl: '/eu' });

  const chave = await screen.findByLabelText('Lembrar de encerrar o MDF-e');
  expect(chave).toBeChecked();
  await fireEvent.press(chave);

  expect(chamadas.find((c) => c.url.endsWith('cadastro.mudar_lembrete'))!.corpo).toEqual({ ligado: 0 });
  expect(await screen.findByLabelText('Lembrar de encerrar o MDF-e')).not.toBeChecked();
});

it('Eu pede o aceite do WhatsApp só com o canal ligado, desligado de início (#76)', async () => {
  servidor(() => ({ caminhoneiro: { lembrete_mdfe: 1, whatsapp_aceito: 0 }, whatsapp_ligado: 0 }));
  await renderRouter('./src/app', { initialUrl: '/eu' });
  expect(await screen.findByLabelText('Lembrar de encerrar o MDF-e')).toBeTruthy();
  expect(screen.queryByLabelText('Receber pelo WhatsApp')).toBeNull();

  servidor((url) => ({ caminhoneiro: { lembrete_mdfe: 1, whatsapp_aceito: url.endsWith('mudar_whatsapp') ? 1 : 0 }, whatsapp_ligado: 1 }));
  await renderRouter('./src/app', { initialUrl: '/eu' });
  const chave = await screen.findByLabelText('Receber pelo WhatsApp');
  expect(chave).not.toBeChecked();
  expect(screen.getAllByText(/Nota Fácil Caminhoneiro/).length).toBeGreaterThan(1); // o topo e o opt-in, que diz de quem vêm as mensagens
  await fireEvent.press(chave);

  expect(chamadas.find((c) => c.url.endsWith('cadastro.mudar_whatsapp'))!.corpo).toEqual({ aceito: 1 });
  expect(await screen.findByLabelText('Receber pelo WhatsApp')).toBeChecked();
});

it('na Empresa, o caminhão com MDF-e aberto mostra só a viagem dele; o outro segue', async () => {
  const aberta = { name: 'NOTA-0', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia' };
  servidor((url) => {
    if (url.endsWith('empresa.minha')) {
      return { empresa: { name: 'EMP-1' }, veiculos: [
        { name: 'V1', placa: 'EMP1111', tipo: 'Tração' }, { name: 'V2', placa: 'EMP2222', tipo: 'Tração' },
        { name: 'R1', placa: 'REB3333', tipo: 'Reboque' },
      ], motoristas: [{ name: 'MO1', nome: 'JOAO MOTORISTA' }] };  // prettier-ignore
    }
    if (url.includes('mdfe_abertos')) return url.endsWith('veiculo=V1') ? [aberta] : [];
    return {};
  });
  await renderRouter('./src/app', { initialUrl: '/nota' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE
  expect(await screen.findByLabelText('Cidade de origem')).toBeTruthy(); // sem caminhão, nada trava
  expect(chamadas.some((c) => c.url.endsWith('eventos.mdfe_abertos'))).toBe(false);
  expect(screen.queryByRole('radio', { name: 'REB-3333' })).toBeNull();

  await fireEvent.press(screen.getByRole('radio', { name: 'EMP-1111' }));
  expect(await screen.findByText(/Goiânia para Uberlândia \(caminhão EMP-1111\) ainda tem o MDF-e aberto/)).toBeTruthy();
  expect(screen.queryByLabelText('Cidade de origem')).toBeNull();

  await fireEvent.press(screen.getByRole('button', { name: 'Escolher outro caminhão' }));
  await fireEvent.press(await screen.findByRole('radio', { name: 'EMP-2222' }));
  expect(chamadas.at(-1)!.url).toMatch(/mdfe_abertos\?veiculo=V2$/);
  expect(screen.getByRole('radio', { name: 'JOAO MOTORISTA' })).toBeTruthy(); // quem recebe os PDFs (#87)
  expect(await screen.findByLabelText('Cidade de origem')).toBeTruthy();
  expect(screen.queryByText(/ainda tem o MDF-e aberto/)).toBeNull();

  await fireEvent.press(screen.getByRole('radio', { name: 'EMP-1111' }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Descarreguei' }));
  expect(chamadas.find((c) => c.url.endsWith('eventos.encerrar'))!.corpo).toEqual({ nota: 'NOTA-0' });
  expect(await screen.findByLabelText('Cidade de origem')).toBeTruthy();
});

it('Eu, de quem é da equipe da Empresa, leva à Empresa e não manda terminar um cadastro que ele não pode fazer', async () => {
  servidor((url) => (url.endsWith('posso_emitir') ? { pode: true, falta: [], da_empresa: true, caminho: 'Certificado próprio', emitente: { razao_social: 'TRANSPORTADORA FICTICIA LTDA' } } : { caminhoneiro: null }));
  await renderRouter('./src/app', { initialUrl: '/eu' });
  expect(await screen.findByText(/Você emite pela Empresa/)).toBeTruthy();
  expect(screen.queryByText(/Termine o cadastro/)).toBeNull();
});

it('Eu, no autônomo, mostra a situação do caminho e não o certificado A1', async () => {
  servidor((url) => url.endsWith('posso_emitir')
    ? { pode: false, falta: ['caminhao'], caminho: 'CNTA', cnta_ativa: false, emitente: null, certificado: null, liberacao: null, aparelho: null }
    : { caminhoneiro: { lembrete_mdfe: 1 } });
  await renderRouter('./src/app', { initialUrl: '/eu' });

  expect(await screen.findByText('Só com CPF')).toBeTruthy();
  expect(screen.getByText('Entre cidades, pela Nota Fiscal Fácil')).toBeTruthy();
  expect(screen.queryByText('Certificado A1')).toBeNull();
});

const PODE = { pode: true, falta: [], caminho: 'Certificado próprio', emitente: { cnpj: '11222333000181', razao_social: 'ZE LTDA' }, certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, liberacao: { situacao: 'Liberado', uf: 'GO', liberado: true }, aparelho: 'CHAVE-PUBLICA-DESTE-APARELHO' };
it.each([
  ['Pode emitir', PODE],
  ['Emite em outro aparelho', { ...PODE, aparelho: 'OUTRA' }],
  ['Falta para emitir', { ...PODE, pode: false, falta: ['rntrc', 'caminhao'] }],
])('Eu diz %s com a resposta do servidor, e mostra cada coisa que falta', async (selo, prontidao) => {
  servidor((url) => (url.endsWith('posso_emitir') ? prontidao : { caminhoneiro: { lembrete_mdfe: 1 } }));
  await renderRouter('./src/app', { initialUrl: '/eu' });

  expect(await screen.findByText(selo)).toBeTruthy();
  expect(Boolean(screen.queryByText('Falta cadastrar um'))).toBe(prontidao.falta.length > 0);
  expect(Boolean(screen.queryByText('Falta informar o número'))).toBe(prontidao.falta.length > 0);
});

it('Sair diz só o que se perde de fato', async () => {
  servidor(() => ({ caminhoneiro: { lembrete_mdfe: 1 } }));
  await renderRouter('./src/app', { initialUrl: '/eu' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Sair' }));
  expect(screen.getByText(/ainda não foi para a sua conta se perde\. As Notas e os rascunhos da sua conta continuam lá\./)).toBeTruthy();
  expect(screen.queryByText(/são apagados/)).toBeNull();
});

it('Criar nota logo depois do Descarreguei espera a SEFAZ e abre sozinha quando ela encerra', async () => {
  const viagem = { name: 'NOTA-0', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia' };
  let situacao = 'Emitindo';
  servidor((url) => (url.includes('mdfe_abertos') ? (situacao ? [{ ...viagem, situacao }] : []) : {}));
  await renderRouter('./src/app', { initialUrl: '/nota' });

  expect(await screen.findByText(/A viagem de Goiânia para Uberlândia ainda espera a resposta da SEFAZ/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Descarreguei' })).toBeNull(); // já foi pedido
  situacao = '';
  expect(await screen.findByRole('button', { name: 'Preencher à mão' }, { timeout: 5000 })).toBeTruthy();
}, 15_000);

it('a SEFAZ recusou o encerramento: o Descarreguei volta', async () => {
  const viagem = { name: 'NOTA-0', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia' };
  let situacao = 'Emitindo';
  servidor((url) => (url.includes('mdfe_abertos') ? [{ ...viagem, situacao }] : {}));
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await screen.findByText(/ainda espera a resposta da SEFAZ/);
  situacao = 'Autorizada';
  expect(await screen.findByRole('button', { name: 'Descarreguei' }, { timeout: 5000 })).toBeTruthy();
}, 15_000);
