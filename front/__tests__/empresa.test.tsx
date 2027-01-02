import { fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

import { esquecerSeguradoras } from '../src/lista-oficial';

jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'empresa.pfx', uri: 'blob:x', base64: 'data:application/x-pkcs12;base64,MIIKpfx' }] }),
}));
jest.mock('../src/arquivo', () => ({ ...jest.requireActual('../src/arquivo'), escolherFoto: async () => ({ tipo: 'application/pdf', corpo: new Blob(['%PDF']) }) }));
jest.mock('../src/crlv', () => ({ lerCaminhao: async () => ({ veiculo: { placa: 'ABC1D23', uf: 'GO', tipo: 'Tração', tp_rod: '01', tp_car: '02', eixos: 3 } }) }));
const CHAVE = 'CHAVE-PUBLICA-DESTE-APARELHO';
jest.mock('../src/aparelho', () => ({ chavePublica: async () => 'CHAVE-PUBLICA-DESTE-APARELHO' }));

// Formato de rota.nucleo.empresa.minha (rota/emissor/test_empresa.py).
const semEmpresa = { empresa: null, convites: [{ name: 'm1', empresa: 'TRANSPORTADORA FICTICIA LTDA', papel: 'Operador' }] };
const daEmpresa = {
  empresa: { name: 'e1', cnpj: '11222333000181', razao_social: 'TRANSPORTADORA FICTICIA LTDA', rntrc: '87654321', seguradora: null, seguradora_cnpj: null, apolice: null, regime: '1', inscricao_estadual: null },
  eu: { membro: 'g1', papel: 'Gestor', pode_emitir: 1 },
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
let respostas: Record<string, unknown> = {};
function servidor(novas: Record<string, unknown>) {
  respostas = novas;
  chamadas.length = 0;
  respostas = { listar_entidades: [], ...respostas };
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const metodo = url.split('.').pop() as string;
    const resposta = respostas[metodo] ?? respostas[metodo.split('?')[0]] ?? {};
    return { json: async () => ({ message: typeof resposta === 'function' ? resposta() : resposta }) };
  }) as unknown as typeof fetch;
}
const corpo = (fim: string) => chamadas.find((c) => c.url.endsWith(fim))?.corpo;
const recusar = (fim: string, erro: string) => {
  const servir = globalThis.fetch;
  globalThis.fetch = jest.fn(async (url: string, init?: RequestInit) => (url.endsWith(fim) ? { json: async () => ({ message: { erro } }) } : servir(url, init))) as unknown as typeof fetch;
};

it('quem ainda não tem Empresa manda o certificado em Documentos: ela nasce do CNPJ', async () => {
  servidor({ minha: semEmpresa, caminhos: [], listar_entidades: [], meus_parceiros: { aguardando: null, parceiros: [] } });
  await renderRouter('./src/app', { initialUrl: '/empresa' });
  await fireEvent.press(await screen.findByRole('link', { name: 'Enviar o certificado' }));
  expect(screen).toHavePathname('/documentos');
});

it('aceita o convite registrando este aparelho', async () => {
  servidor({ minha: semEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa' });

  await fireEvent.changeText(await screen.findByLabelText('Código do convite da TRANSPORTADORA FICTICIA LTDA'), '318204');
  await fireEvent.press(screen.getByRole('button', { name: 'Aceitar o convite da TRANSPORTADORA FICTICIA LTDA' }));
  await waitFor(() => expect(corpo('empresa.aceitar')).toEqual({ membro: 'm1', codigo: '318204', chave_aparelho: CHAVE }));
});

it('com o convite no mesmo e-mail do login, aceita com um toque, sem o segundo código', async () => {
  servidor({ minha: { ...semEmpresa, convites: semEmpresa.convites.map((c) => ({ ...c, pede_codigo: false })) } });
  await renderRouter('./src/app', { initialUrl: '/empresa' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Aceitar o convite da TRANSPORTADORA FICTICIA LTDA' }));
  await waitFor(() => expect(corpo('empresa.aceitar')).toMatchObject({ membro: 'm1', codigo: '', chave_aparelho: CHAVE }));
  expect(screen.queryByLabelText(/^Código do convite/)).toBeNull();
});

it('o Gestor convida quem emite, e a pessoa nova aparece primeiro na lista, com o recado', async () => {
  const nova = { name: 'n1', cpf: '52998224725', email: 'nova@exemplo.com', papel: 'Operador', pode_emitir: 1, situacao: 'Convidado' };
  servidor({ minha: daEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=equipe' });
  await fireEvent.press(await screen.findByRole('link', { name: 'Adicionar pessoa' }));
  await fireEvent.changeText(await screen.findByLabelText('CPF de quem você convida'), '52998224725');
  await fireEvent.changeText(screen.getByLabelText('E-mail de quem você convida'), 'nova@exemplo.com');
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Pode emitir' }));
  respostas.minha = { ...daEmpresa, equipe: [...daEmpresa.equipe, nova] };
  await fireEvent.press(screen.getByRole('button', { name: 'Mandar convite' }));
  await waitFor(() => expect(corpo('empresa.convidar')).toEqual({ cpf: '52998224725', email: 'nova@exemplo.com', papel: 'Operador', pode_emitir: 1 }));
  expect(await screen.findByText('Convite enviado por e-mail.')).toBeTruthy();
  expect(screen.getAllByText(/@exemplo\.com$/)[0]).toHaveTextContent('nova@exemplo.com');
});

it('tirar a pessoa da equipe ou o aparelho dela pergunta antes, e volta para a lista', async () => {
  servidor({ minha: daEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=equipe&qual=o1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Remover o@exemplo.com da equipe' }));
  expect(await screen.findByText('Remover o@exemplo.com da equipe? O acesso à Empresa acaba na hora.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Voltar' }));
  expect(chamadas.some((c) => c.url.endsWith('empresa.remover'))).toBe(false); // um toque só não tira ninguém
  await fireEvent.press(screen.getByRole('button', { name: 'Remover o@exemplo.com da equipe' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, confirmar' }));
  await waitFor(() => expect(corpo('empresa.remover')).toEqual({ membro: 'o1' }));
  expect(await screen.findByRole('heading', { name: 'Equipe do escritório' })).toBeTruthy();

  await renderRouter('./src/app', { initialUrl: '/empresa?ver=aparelhos&qual=a1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Remover o aparelho de o@exemplo.com' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, confirmar' }));
  await waitFor(() => expect(corpo('empresa.remover_aparelho')).toEqual({ nome: 'a1' }));
});

it('o Gestor torna outra pessoa Gestor, tira a gestão de quem já é, e não mexe no próprio acesso', async () => {
  const outro = { name: 'g2', cpf: '10569782520', email: 'x@exemplo.com', papel: 'Gestor', pode_emitir: 1, situacao: 'Ativo' };
  servidor({ minha: { ...daEmpresa, equipe: [...daEmpresa.equipe, outro] } });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=equipe&qual=o1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Tornar o@exemplo.com Gestor' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, confirmar' }));
  await waitFor(() => expect(corpo('empresa.mudar')).toEqual({ membro: 'o1', papel: 'Gestor' }));

  // O CPF também é o de um motorista da frota: o nome dele aparece no lugar do e-mail.
  servidor({ minha: { ...daEmpresa, equipe: [...daEmpresa.equipe, outro] } });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=equipe&qual=g2' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Tirar a gestão de Joao Motorista' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, confirmar' }));
  await waitFor(() => expect(corpo('empresa.mudar')).toEqual({ membro: 'g2', papel: 'Operador' }));

  await renderRouter('./src/app', { initialUrl: '/empresa?ver=equipe&qual=g1' });
  expect(await screen.findByText('É você. Outro Gestor muda o seu acesso.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: /^(Tirar|Remover)/ })).toBeNull();
});

it('o endereço da Empresa se informa e se salva na tela dela', async () => {
  servidor({ minha: daEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=dados' });

  await fireEvent.changeText(await screen.findByLabelText('Rua'), 'Rua do Galpão');
  await fireEvent.changeText(screen.getByLabelText('Número'), '77');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar' }));
  await waitFor(() => expect(corpo('certificado.salvar_emitente')).toMatchObject({ regime: '1', logradouro: 'Rua do Galpão', numero: '77' }));
});

it('o link da Entidade abre os dados da Empresa, avisa de quem ele é, e a escolha vai ao salvar', async () => {
  servidor({ minha: daEmpresa, listar_entidades: ['Sindicato A'], 'entidade_do_convite?codigo=abc': { entidade: 'Sindicato A' } });
  await renderRouter('./src/app', { initialUrl: '/empresa?entidade=abc' });

  expect(await screen.findByText(/O link que você abriu é de Sindicato A/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: /Entidade que trouxe a sua Empresa/ }));
  await fireEvent.press(await screen.findByRole('radio', { name: 'Sindicato A' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar' }));
  await waitFor(() => expect(corpo('empresa.salvar')).toMatchObject({ entidade_origem: 'Sindicato A' }));
});

it('a Empresa do Lucro Presumido fica sabendo em Dados da Empresa que o CT-e ainda não sai', async () => {
  servidor({ minha: daEmpresa, posso_emitir: { pode: true, falta: [], sem_icms: true, da_empresa: true } });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=dados' });
  expect(await screen.findByText('O app ainda não emite CT-e para a sua empresa')).toBeTruthy();
});

it('a Empresa suspensa mostra o motivo e o recurso', async () => {
  const suspensao = { motivo: 'Fraude', descricao: 'Teste', situacao: 'Suspenso', recurso_ate: '2027-01-08', pode_recorrer: true };
  servidor({ minha: daEmpresa, minha_suspensao: { suspensao } });
  await renderRouter('./src/app', { initialUrl: '/empresa' });
  expect(await screen.findByText('Motivo: Fraude.')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Enviar recurso' })).toBeTruthy();
});

it('a Empresa do Simples informa o regime do IBS e da CBS e a alíquota efetiva', async () => {
  servidor({ minha: { ...daEmpresa, empresa: { ...daEmpresa.empresa, regime_regular_ibscbs: 0, aliquota_simples: 0, aliquota_ibs_simples: 0, aliquota_cbs_simples: 0 } } });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=dados' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Dados fiscais (para o contador)' }));
  for (const qual of ['do Simples', 'do IBS no Simples', 'da CBS no Simples']) expect(await screen.findByLabelText(`Alíquota efetiva ${qual} (%)`)).toHaveProp('value', '');
  await fireEvent.changeText(screen.getByLabelText('Alíquota efetiva do Simples (%)'), '7,3');
  await fireEvent.changeText(screen.getByLabelText('Alíquota efetiva do IBS no Simples (%)'), '1,5');
  await fireEvent.changeText(screen.getByLabelText('Alíquota efetiva da CBS no Simples (%)'), '2,25');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar dados fiscais' }));
  await waitFor(() =>
    expect(corpo('certificado.salvar_emitente')).toMatchObject({ regime: '1', aliquota_simples: 7.3, regime_regular_ibscbs: 0, aliquota_ibs_simples: 1.5, aliquota_cbs_simples: 2.25 }),
  );
});

it('o Gestor vê até quando vale o certificado e envia o novo', async () => {
  servidor({ minha: daEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=certificado' });
  expect(await screen.findByText(/Vale até 15\/03\/2027\./)).toBeTruthy();
  expect(screen.getByText('Enviar certificado novo')).toBeTruthy();
});

it('o Operador vê a frota, sem editar', async () => {
  servidor({ minha: { ...daEmpresa, eu: { papel: 'Operador', pode_emitir: 0 }, equipe: undefined, aparelhos: undefined } });
  await renderRouter('./src/app', { initialUrl: '/empresa' });

  expect(await screen.findByText(/Você é Operador\./)).toBeTruthy();
  expect(screen.queryByText('Certificado A1')).toBeNull();
  expect(screen.queryByText('Equipe do escritório')).toBeNull();
  await fireEvent.press(screen.getByRole('link', { name: /^Motoristas/ }));
  expect(screen.queryByRole('link', { name: 'Adicionar motorista' })).toBeNull();
  await fireEvent.press(await screen.findByRole('link', { name: /^Joao Motorista/ }));
  expect(await screen.findByText('105.697.825-20')).toBeTruthy();
  expect(screen.queryByRole('button', { name: /Remover|Convidar|Corrigir/ })).toBeNull();

  await renderRouter('./src/app', { initialUrl: '/empresa?ver=equipe' }); // o endereço do Gestor abre o índice
  expect(await screen.findByText(/Você é Operador\./)).toBeTruthy();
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
  servidor({ minha: daEmpresa, testar_cnpj: { pedido: 'p1' }, 'resposta?pedido=p1': { resultado: { situacao: 'Liberado', liberado: true, uf: 'GO', passo_a_passo: null, pede_confirmacao: false, aviso: null, de_novo: false } } });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=estado' });

  expect(await screen.findByText('Teste do CNPJ no seu estado')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Estado do estabelecimento: escolher' }));
  await fireEvent.press(within(screen.getByLabelText('Estado do estabelecimento')).getByRole('radio', { name: 'Goiás' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Testar o meu CNPJ' }));
  await waitFor(() => expect(corpo('liberacao.testar_cnpj')).toEqual({ uf: 'GO' }));
  expect(await screen.findByText('O CNPJ está liberado para emitir CT-e em Goiás.')).toBeTruthy();
});

it('os dados da Empresa vêm preenchidos: o que falta primeiro, o toque no valor edita ali mesmo e só vai o que mudou', async () => {
  const empresa = { ...daEmpresa.empresa, cep: '74000000', logradouro: 'Rua Um', numero: '10', bairro: 'Centro', municipio: 'Goiânia', uf: 'GO', inscricao_estadual: '101234562', pix: '11222333000181' };
  servidor({ minha: { ...daEmpresa, empresa } });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=dados' });
  await screen.findByText('O que o app já tem');
  expect(screen.queryByText(/^Falta/)).toBeNull(); // o seguro pode ser de quem contrata
  expect(screen.queryByLabelText('RNTRC')).toBeNull(); // fechado, com o valor à vista
  expect(screen.queryByRole('radio')).toBeNull(); // nada de contador no caminho
  await fireEvent.press(screen.getByRole('button', { name: 'RNTRC: 87654321. Trocar' }));
  await fireEvent.changeText(screen.getByLabelText('RNTRC'), '12345678');
  await fireEvent.press(screen.getByRole('button', { name: 'Apólice: Não informado. Trocar' }));
  await fireEvent.changeText(screen.getByLabelText('Apólice'), 'APOL-9');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar' }));
  await waitFor(() => expect(corpo('empresa.salvar')).toMatchObject({ rntrc: '12345678', apolice: 'APOL-9' }));
  expect(await screen.findByText('Dados da Empresa salvos.')).toBeTruthy();
  expect((globalThis.fetch as jest.Mock).mock.calls.some(([u]) => String(u).includes('salvar_emitente'))).toBe(false);
});

it('a Empresa escolhe a seguradora pelo nome, e o CNPJ vai junto ao salvar', async () => {
  esquecerSeguradoras();
  servidor({ minha: daEmpresa, seguradoras: [{ cnpj: '61550141000172', nome: 'Yelum', razao_social: 'YELUM SEGUROS S.A', nomes_antigos: 'Liberty Seguros' }], salvar: daEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=dados' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Seguradora: Não informado. Trocar' }));
  await fireEvent.changeText(await screen.findByLabelText('Seguradora'), 'Liberty');
  await fireEvent.press(await screen.findByRole('button', { name: 'Yelum YELUM SEGUROS S.A' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Apólice: Não informado. Trocar' }));
  await fireEvent.changeText(screen.getByLabelText('Apólice'), 'APOL-1');
  await screen.findByRole('button', { name: /^Seguradora: YELUM SEGUROS S.A, CNPJ/ });
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar' }));
  await waitFor(() => expect(corpo('empresa.salvar')).toMatchObject({ seguradora: 'YELUM SEGUROS S.A', seguradora_cnpj: '61550141000172', apolice: 'APOL-1' }));
});

const joao = daEmpresa.motoristas[0];
const naFicha = async (motorista: object) => {
  servidor({ minha: { ...daEmpresa, motoristas: [motorista] } });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=motoristas&qual=mo1' });
  await screen.findByRole('heading', { name: 'Joao Motorista' });
};

it('o índice resume cada parte, marca o que falta e abre a tela dela', async () => {
  servidor({ minha: { ...daEmpresa, motoristas: [joao, { ...joao, name: 'mo2', acesso: 'Ativo' }, { ...joao, name: 'mo3', acesso: 'Ativo' }] }, posso_emitir: { falta: ['rntrc'], da_empresa: true } });
  await renderRouter('./src/app', { initialUrl: '/empresa' });
  expect(await screen.findByText('3, 2 usam o app')).toBeTruthy();
  expect(screen.getByText('1 caminhão')).toBeTruthy();
  expect(screen.getByText('Vale até 15/03/2027')).toBeTruthy();
  expect(await screen.findAllByText('Falta')).toHaveLength(1);
  expect(screen.queryByLabelText('Nome do motorista')).toBeNull(); // nenhum formulário aberto no índice
  await fireEvent.press(screen.getByRole('link', { name: /^Motoristas/ }));
  expect(await screen.findByRole('link', { name: 'Adicionar motorista' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('link', { name: 'Empresa' }));
  expect(await screen.findByText('3, 2 usam o app')).toBeTruthy();
});

it('a lista vazia explica, e com mais de 8 motoristas dá para procurar pelo nome, sem acento, ou pelo CPF', async () => {
  servidor({ minha: { ...daEmpresa, motoristas: [] } });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=motoristas' });
  expect(await screen.findByText(/^Com o motorista cadastrado/)).toBeTruthy();

  const muitos = Array.from({ length: 9 }, (_, i) => ({ ...joao, name: `mo${i}`, nome: i ? `MOTORISTA ${i}` : 'JOSÉ DA CONCEIÇÃO', cpf: `1056978252${i}` }));
  servidor({ minha: { ...daEmpresa, motoristas: muitos } });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=motoristas' });
  await fireEvent.changeText(await screen.findByLabelText('Procurar motorista'), 'jose da conc');
  expect(screen.queryByText(/^Motorista \d/)).toBeNull();
  expect(screen.getByText('José da Conceição')).toBeTruthy(); // só na tela: na Nota vai como foi cadastrado
  await fireEvent.changeText(screen.getByLabelText('Procurar motorista'), '105.697.825-23');
  expect(screen.getByText('Motorista 3')).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Procurar motorista'), 'ninguém');
  expect(screen.getByText(/^Ninguém na lista com isso/)).toBeTruthy();
});

it('adiciona o motorista já com o convite e volta para a lista, com ele primeiro', async () => {
  const nova = { name: 'mo9', nome: 'ZELIA DE SOUZA', cpf: '52998224725', celular: null, email: 'zelia@exemplo.com', acesso: 'Convidado' };
  const depois = { ...daEmpresa, motoristas: [joao, nova] };
  servidor({ minha: daEmpresa, salvar_motorista: depois });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=motoristas' });
  await fireEvent.press(await screen.findByRole('link', { name: 'Adicionar motorista' }));
  await fireEvent.changeText(await screen.findByLabelText('Nome do motorista'), 'ZELIA DE SOUZA');
  await fireEvent.changeText(screen.getByLabelText('CPF do motorista'), '52998224725');
  expect(screen.queryByLabelText('E-mail do motorista')).toBeNull(); // só com o convite
  expect(screen.queryByLabelText('Celular (WhatsApp)')).toBeNull();
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Já mandar o convite para o app' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar motorista' }));
  expect(await screen.findByText('Para convidar, informe o e-mail: o código vai para ele.')).toBeTruthy();
  expect(corpo('salvar_motorista')).toBeUndefined();

  await fireEvent.changeText(screen.getByLabelText('E-mail do motorista'), 'zelia@exemplo.com');
  respostas.minha = depois;
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar motorista' }));
  expect(await screen.findByText('Motorista salvo. O convite foi para o e-mail dele.')).toBeTruthy();
  expect(corpo('convidar_motorista')).toEqual({ motorista: 'mo9', email: 'zelia@exemplo.com' });
  expect(screen.getAllByText(/^(Zelia|Joao)/)[0]).toHaveTextContent('Zelia de Souza');
});

it('a recusa do servidor fica junto do campo, e o convite que falhou não perde o motorista salvo', async () => {
  servidor({ minha: daEmpresa, salvar_motorista: daEmpresa });
  recusar('salvar_motorista', 'Este CPF já está entre os motoristas da Empresa.');
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=motoristas&qual=novo' });
  await fireEvent.changeText(await screen.findByLabelText('CPF do motorista'), '10569782520');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar motorista' }));
  expect(await screen.findByText('Este CPF já está entre os motoristas da Empresa.')).toBeTruthy();
  const vista = JSON.stringify(screen.toJSON());
  expect(vista.indexOf('Este CPF já está')).toBeLessThan(vista.indexOf('Já mandar o convite'));

  servidor({ minha: daEmpresa, salvar_motorista: daEmpresa });
  recusar('convidar_motorista', 'O e-mail não saiu.');
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Já mandar o convite para o app' }));
  await fireEvent.changeText(screen.getByLabelText('E-mail do motorista'), 'joao@exemplo.com');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar motorista' }));
  expect(await screen.findByText('Motorista salvo, mas o convite não saiu: O e-mail não saiu.')).toBeTruthy();
});

it('na ficha, o Gestor convida, pede o e-mail que falta, manda outro código e tira o acesso', async () => {
  await naFicha(joao);
  await fireEvent.changeText(screen.getByLabelText('E-mail do motorista'), 'joao@exemplo.com');
  await fireEvent.press(screen.getByRole('button', { name: 'Convidar Joao Motorista para o app' }));
  await waitFor(() => expect(corpo('empresa.convidar_motorista')).toEqual({ motorista: 'mo1', email: 'joao@exemplo.com' }));
  expect(await screen.findByText('Convite enviado por e-mail.')).toBeTruthy();
  expect(screen.getByText('Convidar para o app')).toBeTruthy(); // o nome fica só para quem ouve a tela

  // O e-mail que foi errado se corrige nos dados; quem já foi convidado recebe outro código.
  await naFicha({ ...joao, email: 'joa@exemplo.com', acesso: 'Convidado' });
  await fireEvent.press(screen.getByRole('button', { name: 'Mandar outro código a Joao Motorista' }));
  await waitFor(() => expect(corpo('empresa.convidar_motorista')).toEqual({ motorista: 'mo1', email: 'joa@exemplo.com' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Nome do motorista: Joao Motorista. Trocar' }));
  expect(screen.getByLabelText('Nome do motorista').props.value).toBe('JOAO MOTORISTA');
  await fireEvent.press(screen.getByRole('button', { name: 'E-mail do motorista: joa@exemplo.com. Trocar' }));
  await fireEvent.changeText(screen.getByLabelText('E-mail do motorista'), 'joao@exemplo.com');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar motorista' }));
  await waitFor(() => expect(corpo('salvar_motorista')).toMatchObject({ motorista: 'mo1', nome: 'JOAO MOTORISTA', email: 'joao@exemplo.com' }));

  await naFicha({ ...joao, email: 'joao@exemplo.com', acesso: 'Ativo' });
  expect(screen.getByText('Vê as próprias viagens no app.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: /^Convidar/ })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Tirar o acesso de Joao Motorista' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, confirmar' }));
  await waitFor(() => expect(corpo('empresa.tirar_acesso')).toEqual({ motorista: 'mo1' }));
});

it('o caminhão se adiciona com as escolhas fechadas e se remove pela ficha', async () => {
  servidor({ minha: daEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=caminhoes&qual=novo' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' }));
  await fireEvent.changeText(await screen.findByLabelText('Placa'), 'ABC1D23');
  expect(screen.queryByRole('radio', { name: 'Goiás' })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Estado da placa: escolher' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Goiás' }));
  await fireEvent.changeText(screen.getByLabelText('Peso do caminhão vazio (tara), em kg'), '9.000');
  await fireEvent.press(screen.getByRole('button', { name: 'Tipo do caminhão: escolher' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Truck' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Tipo da carroceria: escolher' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Baú' }));
  expect(screen.getByRole('button', { name: 'Tipo da carroceria: Baú. Trocar' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar caminhão' }));
  await waitFor(() => expect(corpo('salvar_veiculo')).toMatchObject({ tipo: 'Tração', placa: 'ABC1D23', uf: 'GO', tara: 9000, tp_rod: '01', tp_car: '02', proprietario_sou_eu: 1 }));
  expect(await screen.findByText('Caminhão salvo.')).toBeTruthy();

  await renderRouter('./src/app', { initialUrl: '/empresa?ver=caminhoes&qual=v1' });
  await fireEvent.press(await screen.findByRole('button', { name: /^Remover EMP/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, confirmar' }));
  await waitFor(() => expect(corpo('remover_da_frota')).toEqual({ doctype: 'Veiculo', nome: 'v1' }));
});

it('a foto do documento preenche o caminhão, e só o peso fica para digitar', async () => {
  servidor({ minha: daEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=caminhoes&qual=novo' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Fotografar o documento' }));
  expect(await screen.findByText('Falta 1 informação')).toBeTruthy();
  expect(screen.getByRole('button', { name: /^Placa: ABC/ })).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Peso vazio (tara), em kg'), '9.000');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar caminhão' }));
  await waitFor(() => expect(corpo('salvar_veiculo')).toMatchObject({ tipo: 'Tração', placa: 'ABC1D23', uf: 'GO', tara: 9000, eixos: 3, proprietario_sou_eu: 1 }));
});

it.each([['o CNPJ da Empresa', '11222333000181', 1], ['outro CNPJ da mesma pessoa', '99888777000166', 0]])('o RNTRC da Empresa só é conferido na ANTT com %s', async (_, cnpj, vezes) => {
  servidor({ minha: daEmpresa, meu_certificado: { emitente: { cnpj }, certificado: { situacao: 'Ativo' } }, conferir_rntrc: { pedido: 'p1' }, 'resposta?pedido=p1': { resultado: { situacao: 'Confirmado', texto: 'Está no nome da Empresa.' } } });
  await renderRouter('./src/app', { initialUrl: '/empresa?ver=dados' });
  await screen.findByRole('button', { name: 'RNTRC: 87654321. Trocar' });
  await waitFor(() => expect(chamadas.some((c) => c.url.endsWith('meu_certificado'))).toBe(true));
  if (vezes) expect(await screen.findByText('Confirmado na ANTT')).toBeTruthy();
  else expect(corpo('conferir_rntrc')).toBeUndefined();
});

describe('o Gestor novo, do cadastro à primeira Nota', () => {
  const nova = { ...daEmpresa, empresa: { ...daEmpresa.empresa, regime: null }, eu: { ...daEmpresa.eu, dirige: false }, veiculos: [], motoristas: [] };

  it('o que a Receita e a SEFAZ acharam vem preenchido, e salvar leva ao caminhão', async () => {
    const completa = { ...nova, empresa: { ...nova.empresa, regime: '3', logradouro: 'Rua Um', inscricao_estadual: '101234562', pix: '11222333000181' } };
    let salvo = false;
    servidor({
      minha: () => (salvo ? completa : nova), salvar_emitente: () => ((salvo = true), {}),
      cnpj: { cep: '74000000', logradouro: 'Rua Um', numero: '10', bairro: 'Centro', municipio: 'Goiânia', uf: 'GO', regime: '3' },
      meu_certificado: { emitente: { cnpj: '11222333000181', inscricao_estadual: '101234562' }, certificado: { situacao: 'Ativo' } },
    });
    await renderRouter('./src/app', { initialUrl: '/empresa?ver=dados' });
    expect(await screen.findByRole('button', { name: 'Rua: Rua Um. Trocar' })).toBeTruthy();
    await screen.findByDisplayValue('101234562').catch(() => screen.findByRole('button', { name: 'Inscrição estadual: 101234562. Trocar' }));
    await fireEvent.press(screen.getByRole('button', { name: /^11\.222\.333\/0001.81$/ }));
    await fireEvent.press(screen.getByRole('button', { name: 'Salvar' }));
    await waitFor(() => expect(corpo('empresa.salvar')).toMatchObject({ pix: '11222333000181' }));
    await waitFor(() => expect(corpo('salvar_emitente')).toMatchObject({ da_empresa: 1, regime: '3', logradouro: 'Rua Um', inscricao_estadual: '101234562' }));
    expect(await screen.findByRole('link', { name: 'Cadastrar o caminhão' })).toBeTruthy();
  });

  it('quem também dirige entra nos motoristas com um toque, e dali segue para a Nota', async () => {
    const completa = { ...daEmpresa, empresa: { ...daEmpresa.empresa, logradouro: 'Rua Um', inscricao_estadual: '101234562', pix: '11222333000181' }, motoristas: [], eu: { ...daEmpresa.eu, dirige: false } };
    let dirige = false;
    servidor({ minha: () => (dirige ? { ...completa, motoristas: daEmpresa.motoristas, eu: { ...completa.eu, dirige } } : completa), eu_dirijo: () => ((dirige = true), {}) });
    await renderRouter('./src/app', { initialUrl: '/empresa?ver=motoristas' });
    await fireEvent.press(await screen.findByRole('button', { name: 'Eu também dirijo' }));
    expect(await screen.findByText('Você entrou nos motoristas.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Eu também dirijo' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Criar nota' })).toBeTruthy();
  });
});
