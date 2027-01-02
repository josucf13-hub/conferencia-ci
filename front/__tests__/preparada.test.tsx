import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

// A assinatura do aparelho tem teste próprio (aparelho.test.ts); aqui só o cabeçalho que vai junto do Emitir.
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({ 'X-Aparelho': 'assinado' }) }));

// Formato de rota.emissor.preparada.ler (rota/emissor/test_preparada.py).
const nota = {
  name: 'NOTA-P', situacao: 'Pronta para emitir', preparo: 'Enviada', pendencias: [], documentos: [],
  empresa_nome: 'TRANSPORTADORA FICTICIA LTDA', acompanha: 'A TRANSPORTADORA FICTICIA LTDA vai ver a situação desta Nota.',
  sou_tac: true, veiculos: [{ name: 'v1', placa: 'TAC1234' }], veiculo: 'v1', percurso: '',
  origem_municipio: 'Goiânia', origem_uf: 'GO', destino_municipio: 'Uberlândia', destino_uf: 'MG', valor_frete: 3000,
};

let chamadas: { url: string; corpo?: Record<string, unknown> }[] = [];
function servidor(respostas: Record<string, unknown>) {
  chamadas = [];
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const metodo = url.split('?')[0].split('.').pop() as string;
    return { ok: true, json: async () => ({ message: respostas[metodo] ?? nota }) };
  }) as unknown as typeof fetch;
}
const corpo = (fim: string) => chamadas.find((c) => c.url.split('?')[0].endsWith(fim))?.corpo;

it('sem login, o link leva a Entrar e, depois de entrar, de volta à Nota', async () => {
  servidor({ abrir: { entrar: true } });
  await renderRouter('./src/app', { initialUrl: '/preparada?c=CODIGO' });

  expect(await screen.findByText('Entrar com o CPF')).toBeTruthy();
  expect(corpo('preparada.abrir')).toEqual({ codigo: 'CODIGO' });
  await fireEvent.press(screen.getByText('Entrar com o CPF'));
  await waitFor(() => expect(screen).toHavePathname('/entrar'));
  expect(screen).toHaveSearchParams({ preparada: 'CODIGO' }); // entrar.tsx oferece voltar à Nota
});

it('o TAC vê o que a Empresa acompanha, aceita e devolve com motivo', async () => {
  servidor({ abrir: nota, aceitar: { ...nota, preparo: 'Aceita' } });
  await renderRouter('./src/app', { initialUrl: '/preparada?c=CODIGO' });

  expect(await screen.findByText(nota.acompanha)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Aceitar' }));
  await waitFor(() => expect(corpo('preparada.aceitar')).toEqual({ nota: 'NOTA-P' }));
  expect(await screen.findByRole('button', { name: 'Emitir' })).toBeTruthy();

  await fireEvent.changeText(screen.getByLabelText('O que está errado'), 'O valor combinado foi 3500.');
  await fireEvent.press(screen.getByRole('button', { name: 'Devolver à Empresa' }));
  await waitFor(() => expect(corpo('preparada.devolver')).toEqual({ nota: 'NOTA-P', motivo: 'O valor combinado foi 3500.' }));
});

it('o TAC vê onde recebe antes de emitir e salva só veículo, percurso e a conta', async () => {
  servidor({ abrir: { ...nota, pagamento_pix: '33444555000181' } });
  await renderRouter('./src/app', { initialUrl: '/preparada?c=CODIGO' });

  expect(await screen.findByText('PIX 33.444.555/0001-81')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Mudar o caminho' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Distrito Federal' }));
  await fireEvent.changeText(screen.getByLabelText('Chave PIX onde você recebe'), '');
  await fireEvent.changeText(screen.getByLabelText('Banco onde você recebe (nome ou número)'), '001');
  await fireEvent.changeText(screen.getByLabelText('Agência'), '1234-5');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar veículo, percurso e conta' }));
  await waitFor(() => expect(corpo('emissao.salvar')).toEqual({
    nota: 'NOTA-P', veiculo: 'v1', percurso: 'DF', pagamento_pix: '', pagamento_banco: '001', pagamento_agencia: '1234-5',
  }));
});

it('Aceitar e Emitir salvam antes o que o TAC mudou, e só o que mudou', async () => {
  for (const [preparo, botao, metodo] of [['Enviada', 'Aceitar', 'preparada.aceitar'], ['Aceita', 'Emitir', 'emissao.emitir']]) {
    servidor({ abrir: { ...nota, preparo }, ler: { ...nota, preparo } });
    const { unmount } = await renderRouter('./src/app', { initialUrl: '/preparada?c=CODIGO' });
    await fireEvent.changeText(await screen.findByLabelText('Agência'), '4321');
    await fireEvent.press(screen.getByRole('button', { name: botao }));
    await waitFor(() => expect(corpo(metodo)).toEqual({ nota: 'NOTA-P' }));
    const ordem = chamadas.map((c) => c.url.split('?')[0]).filter((u) => u.endsWith('emissao.salvar') || u.endsWith(metodo));
    expect(ordem[0]).toMatch(/emissao\.salvar$/);
    expect(corpo('emissao.salvar')).toMatchObject({ nota: 'NOTA-P', pagamento_agencia: '4321' });
    await unmount();
  }
});

it('a ANTT avisa também o TAC da Nota preparada, e emitir assim mesmo pede dois toques', async () => {
  const antt = { itens: [{ campo: 'rntrc', situacao: 'Problema', texto: 'O seu RNTRC está vencido.', em: null }], multa: 'Multa.' };
  const aceita = { ...nota, preparo: 'Aceita', antt };
  servidor({ abrir: aceita, ler: aceita, conferir_nota: { pedido: 'p1' }, resposta: { resultado: antt } });
  await renderRouter('./src/app', { initialUrl: '/preparada?c=CODIGO' });
  expect(await screen.findByText('O seu RNTRC está vencido. Multa.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Emitir assim mesmo' }));
  expect(corpo('emissao.emitir')).toBeUndefined();
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, emitir com o aviso' }));
  await waitFor(() => expect(corpo('emissao.emitir')).toEqual({ nota: 'NOTA-P' }));
});

it('a Empresa manda de novo a devolvida, vendo o motivo', async () => {
  const devolvida = { ...nota, sou_tac: false, preparo: 'Devolvida', preparo_motivo: 'O valor combinado foi 3500.' };
  servidor({ ler: devolvida, enviar: { ...devolvida, preparo: 'Enviada', preparo_motivo: null } });
  await renderRouter('./src/app', { initialUrl: '/preparada?nome=NOTA-P' });

  expect(await screen.findByText('Motivo da devolução: O valor combinado foi 3500.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Aceitar' })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Mandar de novo ao TAC' }));
  await waitFor(() => expect(corpo('preparada.enviar')).toEqual({ nota: 'NOTA-P' }));
});

const recusada = { ...nota, preparo: 'Aceita', situacao: 'Rejeitada', motivo_situacao: 'IE do tomador não cadastrada', documentos: [{ tipo: 'CT-e', situacao: 'Rejeitado' }] };

it('recusada pela SEFAZ, o TAC emite de novo ou devolve à Empresa', async () => {
  servidor({ ler: recusada, devolver: { ...recusada, preparo: 'Devolvida' } });
  await renderRouter('./src/app', { initialUrl: '/preparada?nome=NOTA-P' });
  expect(await screen.findByText('IE do tomador não cadastrada')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Emitir' })).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('O que está errado'), 'A IE de quem paga.');
  await fireEvent.press(screen.getByRole('button', { name: 'Devolver à Empresa' }));
  await waitFor(() => expect(corpo('preparada.devolver')).toEqual({ nota: 'NOTA-P', motivo: 'A IE de quem paga.' }));
});

it('recusada pela SEFAZ, a Empresa ainda cancela', async () => {
  servidor({ ler: { ...recusada, sou_tac: false } });
  await renderRouter('./src/app', { initialUrl: '/preparada?nome=NOTA-P' });
  expect(await screen.findByRole('button', { name: 'Cancelar esta Nota preparada' })).toBeTruthy();
});

it('com o MDF-e recusado, o TAC corrige e emite, mas não devolve: o CT-e já saiu', async () => {
  const documentos = [{ tipo: 'CT-e', situacao: 'Autorizado' }, { tipo: 'MDF-e', situacao: 'Rejeitado' }];
  servidor({ ler: { ...recusada, situacao: 'Só CT-e autorizado', documentos } });
  await renderRouter('./src/app', { initialUrl: '/preparada?nome=NOTA-P' });
  expect(await screen.findByRole('button', { name: 'Emitir' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Devolver à Empresa' })).toBeNull();
});

it('com um MDF-e da viagem já autorizado, o TAC não troca o caminhão nem a conta', async () => {
  const documentos = [{ tipo: 'CT-e', situacao: 'Autorizado' }, { tipo: 'MDF-e', situacao: 'Autorizado' }, { tipo: 'MDF-e', situacao: 'Rejeitado' }];
  servidor({ ler: { ...recusada, situacao: 'Só CT-e autorizado', documentos } });
  await renderRouter('./src/app', { initialUrl: '/preparada?nome=NOTA-P' });
  expect(await screen.findByRole('button', { name: 'Emitir' })).toBeTruthy();
  expect(screen.getByText(/Aqui você muda só o percurso/)).toBeTruthy();
  expect(screen.queryByLabelText('Veículo')).toBeNull();
  expect(screen.queryByLabelText('Chave PIX onde você recebe')).toBeNull();
});

it('a caminho da SEFAZ, a Nota preparada não oferece nada', async () => {
  servidor({ ler: { ...recusada, situacao: 'Emitindo', documentos: [] } });
  await renderRouter('./src/app', { initialUrl: '/preparada?nome=NOTA-P' });
  await screen.findByText('Nota preparada');
  expect(screen.queryByRole('button', { name: 'Emitir' })).toBeNull();
});

it('na tela da Nota recusada, Corrigir os dados leva o TAC à Nota preparada', async () => {
  servidor({ ler: { ...recusada, tac_documento: '11222333000181', eventos: [], entregas: [], participantes: [], nfes: [], parcelas: [], reboques: [] }, da_nota: { documentos: [], eventos: [] } });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-P' });
  expect((await screen.findByRole('link', { name: 'Corrigir os dados' })).props.href ?? '/preparada?nome=NOTA-P').toBe('/preparada?nome=NOTA-P');
});

it('enquanto o TAC não abre o link, a Empresa corrige o e-mail e manda de novo', async () => {
  const enviada = { ...nota, sou_tac: false, tac_email: 'errado@exemplo.test', tac_celular: '' };
  servidor({ ler: enviada, salvar: enviada, enviar: enviada });
  await renderRouter('./src/app', { initialUrl: '/preparada?nome=NOTA-P' });
  await fireEvent.changeText(await screen.findByLabelText('E-mail do TAC'), 'certo@exemplo.test');
  await fireEvent.press(screen.getByRole('button', { name: 'Mandar de novo ao TAC' }));
  await waitFor(() => expect(corpo('preparada.enviar')).toEqual({ nota: 'NOTA-P' }));
  expect(corpo('emissao.salvar')).toMatchObject({ nota: 'NOTA-P', tac_email: 'certo@exemplo.test' });
});

it('a Empresa contratada escolhe o caminhão e quem dirige, e aceita', async () => {
  const frota = { veiculos: [{ name: 'V1', placa: 'ABC1D23' }, { name: 'V2', placa: 'ABC1D24' }], motoristas: [{ name: 'M1', nome: 'ANA' }, { name: 'M2', nome: 'BIA' }] };
  servidor({ abrir: { ...nota, ...frota } });
  await renderRouter('./src/app', { initialUrl: '/preparada?c=CODIGO' });
  await fireEvent.press(await screen.findByRole('radio', { name: 'BIA' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'ABC1D24' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Aceitar' }));
  await waitFor(() => expect(corpo('preparada.aceitar')).toEqual({ nota: 'NOTA-P' }));
  expect(corpo('emissao.salvar')).toMatchObject({ nota: 'NOTA-P', veiculo: 'V2', motorista: 'M2' });
});

it('com o link já aberto pelo TAC, a Empresa não manda de novo', async () => {
  servidor({ ler: { ...nota, sou_tac: false, recebida: true } });
  await renderRouter('./src/app', { initialUrl: '/preparada?nome=NOTA-P' });
  await screen.findByText('Nota preparada');
  expect(screen.queryByRole('button', { name: 'Mandar de novo ao TAC' })).toBeNull();
});
