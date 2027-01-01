import { fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

import { esquecerSeguradoras } from '../src/lista-oficial';

jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'empresa.pfx', uri: 'blob:x', base64: 'data:application/x-pkcs12;base64,MIIKpfx' }] }),
}));
const CHAVE = 'CHAVE-PUBLICA-DESTE-APARELHO';
jest.mock('../src/aparelho', () => ({ chavePublica: async () => 'CHAVE-PUBLICA-DESTE-APARELHO' }));

// Formato de rota.nucleo.empresa.minha (rota/emissor/test_empresa.py).
const semEmpresa = { empresa: null, convites: [{ name: 'm1', empresa: 'TRANSPORTADORA FICTICIA LTDA', papel: 'Operador' }] };
const daEmpresa = {
  empresa: { name: 'e1', cnpj: '11222333000181', razao_social: 'TRANSPORTADORA FICTICIA LTDA', rntrc: '87654321', seguradora: null, seguradora_cnpj: null, apolice: null, regime: '1', inscricao_estadual: null },
  eu: { papel: 'Gestor', pode_emitir: 1 },
  veiculos: [{ name: 'v1', tipo: 'Tração', placa: 'EMP1234', tara: 9000 }],
  motoristas: [{ name: 'mo1', nome: 'JOAO MOTORISTA', cpf: '10569782520', celular: '61988887777', email: null }],
  equipe: [
    { name: 'g1', cpf: '23108587811', email: 'g@exemplo.com', papel: 'Gestor', pode_emitir: 1, situacao: 'Ativo' },
    { name: 'o1', cpf: '45452133917', email: 'o@exemplo.com', papel: 'Operador', pode_emitir: 0, situacao: 'Ativo' },
  ],
  aparelhos: [{ name: 'a1', cpf: '45452133917', descricao: 'Chrome no Android', registrado_em: '2026-12-23 10:00:00' }],
  convites: [],
  certificado_validade: '2027-03-15',
};

const chamadas: { url: string; corpo?: unknown }[] = [];
function servidor(respostas: Record<string, unknown>) {
  chamadas.length = 0;
  respostas = { listar_entidades: [], ...respostas };
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    return { json: async () => ({ message: respostas[url.split('.').pop() as string] ?? {} }) };
  }) as unknown as typeof fetch;
}
const corpo = (fim: string) => chamadas.find((c) => c.url.endsWith(fim))?.corpo;

it('cadastra a Empresa enviando o A1 com a chave deste aparelho', async () => {
  servidor({ minha: semEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Escolher arquivo .pfx' }));
  await fireEvent.changeText(screen.getByLabelText('Senha do certificado'), 'senha-ficticia');
  await fireEvent.press(screen.getByRole('checkbox', { name: /uso do certificado A1/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Cadastrar Empresa' }));

  await waitFor(() => expect(corpo('empresa.criar')).toEqual({}));
  expect(corpo('certificado.enviar')).toEqual({ pfx_secret: 'MIIKpfx', password: 'senha-ficticia', chave_aparelho: CHAVE, aceite_do_termo: 1 });
});

it('no site de teste, a Empresa lê e aceita o aviso, e a recusa do envio aparece junto do botão', async () => {
  const teste = 'Este é um site de teste. A chave fica cifrada.';
  servidor({ minha: semEmpresa, meu_certificado: { teste } });
  const responde = globalThis.fetch;
  globalThis.fetch = ((url: string, init?: RequestInit) => {
    const resposta = responde(url, init);
    return url.endsWith('certificado.enviar')
      ? Promise.resolve({ json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: 'Senha errada ou arquivo que não é um certificado A1 (.pfx).' })]) }) })
      : resposta;
  }) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/empresa' });

  expect(await screen.findByRole('status', { name: new RegExp(teste) })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Escolher arquivo .pfx' }));
  await fireEvent.changeText(screen.getByLabelText('Senha do certificado'), 'outra');
  await fireEvent.press(screen.getByRole('checkbox', { name: /uso do certificado A1/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Cadastrar Empresa' }));
  expect(await screen.findByRole('alert', { name: /Senha errada/ })).toBeTruthy();
  expect(corpo('certificado.enviar')).toMatchObject({ aceite_do_teste: 0 });
  const tela = JSON.stringify(screen.toJSON());
  expect(tela.match(/Senha errada/g)).toHaveLength(1);
  expect(tela.indexOf('Senha errada')).toBeGreaterThan(tela.indexOf('Li o Termo de guarda')); // depois da última caixa, junto do botão

  chamadas.length = 0;
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Li e aceito enviar meu certificado para o teste' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Cadastrar Empresa' }));
  await waitFor(() => expect(corpo('certificado.enviar')).toMatchObject({ aceite_do_teste: 1 }));
});

it('aceita o convite registrando este aparelho', async () => {
  servidor({ minha: semEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa' });

  await fireEvent.changeText(await screen.findByLabelText('Código do convite da TRANSPORTADORA FICTICIA LTDA'), '318204');
  await fireEvent.press(screen.getByRole('button', { name: 'Aceitar o convite da TRANSPORTADORA FICTICIA LTDA' }));
  await waitFor(() => expect(corpo('empresa.aceitar')).toEqual({ membro: 'm1', codigo: '318204', chave_aparelho: CHAVE }));
});

it('o Gestor convida quem emite, remove pessoa e aparelho', async () => {
  servidor({ minha: daEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa' });

  await fireEvent.changeText(await screen.findByLabelText('CPF de quem você convida'), '52998224725');
  await fireEvent.changeText(screen.getByLabelText('E-mail de quem você convida'), 'nova@exemplo.com');
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Pode emitir' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Convidar' }));
  await waitFor(() => expect(corpo('empresa.convidar')).toEqual({ cpf: '52998224725', email: 'nova@exemplo.com', papel: 'Operador', pode_emitir: 1 }));

  await fireEvent.press(screen.getByRole('button', { name: 'Remover 454.521.339-17 da equipe' }));
  await waitFor(() => expect(corpo('empresa.remover')).toEqual({ membro: 'o1' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Remover o aparelho de 454.521.339-17' }));
  await waitFor(() => expect(corpo('empresa.remover_aparelho')).toEqual({ nome: 'a1' }));
  expect(screen.queryByRole('button', { name: 'Remover 231.085.878-11 da equipe' })).toBeNull(); // o próprio Gestor
});

it('a Empresa do Simples informa o regime do IBS e da CBS e a alíquota efetiva', async () => {
  servidor({ minha: { ...daEmpresa, empresa: { ...daEmpresa.empresa, regime_regular_ibscbs: 0, aliquota_simples: 0, aliquota_ibs_simples: 0, aliquota_cbs_simples: 0 } } });
  await renderRouter('./src/app', { initialUrl: '/empresa' });

  for (const qual of ['do Simples', 'do IBS no Simples', 'da CBS no Simples']) expect(await screen.findByLabelText(`Alíquota efetiva ${qual} (%)`)).toHaveProp('value', '');
  await fireEvent.changeText(screen.getByLabelText('Alíquota efetiva do Simples (%)'), '7,3');
  await fireEvent.changeText(screen.getByLabelText('Alíquota efetiva do IBS no Simples (%)'), '1,5');
  await fireEvent.changeText(screen.getByLabelText('Alíquota efetiva da CBS no Simples (%)'), '2,25');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar regime e inscrição' }));
  await waitFor(() =>
    expect(corpo('certificado.salvar_emitente')).toMatchObject({ regime: '1', aliquota_simples: 7.3, regime_regular_ibscbs: 0, aliquota_ibs_simples: 1.5, aliquota_cbs_simples: 2.25 }),
  );
});

it('o Gestor vê até quando vale o certificado e envia o novo', async () => {
  servidor({ minha: daEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa' });
  expect(await screen.findByText(/Vale até 15\/03\/2027\./)).toBeTruthy();
  expect(screen.getByText('Enviar certificado novo')).toBeTruthy();
});

it('o Operador vê a frota, sem editar', async () => {
  servidor({ minha: { ...daEmpresa, eu: { papel: 'Operador', pode_emitir: 0 }, equipe: undefined, aparelhos: undefined } });
  await renderRouter('./src/app', { initialUrl: '/empresa' });

  expect(screen.queryByText('Enviar certificado novo')).toBeNull();
  expect(await screen.findByText('JOAO MOTORISTA, CPF 105.697.825-20')).toBeTruthy();
  expect(screen.getByText(/Você é Operador\./)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Remover EMP-1234' })).toBeNull();
  expect(screen.queryByLabelText('CPF de quem você convida')).toBeNull();
});

it('quem tem cadastro de caminhoneiro vê na tela por que não entra na equipe', async () => {
  // Resposta de frappe.throw (417 com _server_messages), com a mensagem de rota.nucleo.empresa.
  const recusa = 'Você já tem cadastro de caminhoneiro. Nesta primeira versão do app, a mesma pessoa não pode ser caminhoneiro e estar na equipe de uma Empresa.';
  servidor({ minha: semEmpresa });
  const sucesso = globalThis.fetch as jest.Mock;
  globalThis.fetch = jest.fn(async (url: string, init?: object) =>
    url.endsWith('empresa.aceitar')
      ? { json: async () => ({ exc_type: 'ValidationError', _server_messages: JSON.stringify([JSON.stringify({ message: recusa })]) }) }
      : sucesso(url, init),
  ) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/empresa' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Aceitar o convite da TRANSPORTADORA FICTICIA LTDA' }));

  expect(await screen.findByRole('alert', { name: recusa })).toBeTruthy();
});

it('o Gestor testa se o CNPJ da Empresa já emite CT-e na UF (#83)', async () => {
  servidor({ minha: daEmpresa, testar_cnpj: { situacao: 'Liberado', liberado: true, uf: 'GO', passo_a_passo: null, pede_confirmacao: false, aviso: null, de_novo: false } });
  await renderRouter('./src/app', { initialUrl: '/empresa' });

  expect(await screen.findByText('Teste do CNPJ no seu estado')).toBeTruthy();
  await fireEvent.press(within(screen.getByLabelText('Estado do estabelecimento')).getByRole('radio', { name: 'Goiás' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Testar o meu CNPJ' }));
  await waitFor(() => expect(corpo('liberacao.testar_cnpj')).toEqual({ uf: 'GO' }));
  expect(await screen.findByText('O CNPJ está liberado para emitir CT-e em Goiás.')).toBeTruthy();
});

it('convidar alguém não apaga o RNTRC e a apólice ainda não salvos', async () => {
  servidor({ minha: daEmpresa, convidar: {} });
  await renderRouter('./src/app', { initialUrl: '/empresa' });
  await fireEvent.changeText(await screen.findByLabelText('RNTRC'), '12345678');
  await fireEvent.changeText(screen.getByLabelText('Apólice'), 'APOL-9');
  await fireEvent.press(screen.getByRole('button', { name: 'Convidar' }));
  await waitFor(() => expect(chamadas.filter((c) => c.url.endsWith('empresa.minha'))).toHaveLength(2));
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar dados da Empresa' }));
  await waitFor(() => expect(corpo('empresa.salvar')).toMatchObject({ rntrc: '12345678', apolice: 'APOL-9' }));
});

it('a Empresa escolhe a seguradora pelo nome, e o CNPJ vai junto ao salvar', async () => {
  esquecerSeguradoras();
  servidor({ minha: daEmpresa, seguradoras: [{ cnpj: '61550141000172', nome: 'Yelum', razao_social: 'YELUM SEGUROS S.A', nomes_antigos: 'Liberty Seguros' }], salvar: daEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa' });
  await fireEvent.changeText(await screen.findByLabelText('Seguradora'), 'Liberty');
  await fireEvent.press(await screen.findByRole('button', { name: 'Yelum YELUM SEGUROS S.A' }));
  await fireEvent.changeText(await screen.findByLabelText('Apólice'), 'APOL-1');
  await screen.findByRole('button', { name: /^Seguradora: YELUM SEGUROS S.A, CNPJ/ });
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar dados da Empresa' }));
  await waitFor(() => expect(corpo('empresa.salvar')).toMatchObject({ seguradora: 'YELUM SEGUROS S.A', seguradora_cnpj: '61550141000172', apolice: 'APOL-1' }));
});
