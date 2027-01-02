import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { esquecerSeguradoras } from '../src/lista-oficial';
import { ouvirCadastro } from '../src/para-emitir';

jest.mock('expo-document-picker', () => ({
  // Como o seletor da web devolve: o arquivo lido como data URL.
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'empresa.pfx', uri: 'blob:x', base64: 'data:application/x-pkcs12;base64,MIIKpfx' }] }),
}));

// O par do aparelho (src/aparelho.ts, com teste próprio): aqui só a chave pública deste navegador.
const CHAVE = 'CHAVE-PUBLICA-DESTE-APARELHO';
jest.mock('../src/aparelho', () => ({ chavePublica: async () => 'CHAVE-PUBLICA-DESTE-APARELHO' }));

// Respostas copiadas de rota/nucleo/test_cadastro.py (a API de cadastro do Núcleo).
const caminhos = [
  { caminho: 'Certificado próprio', titulo: 'Tenho CNPJ', explicacao: 'Você emite com o seu CNPJ. É um plano pago, com 15 dias grátis para testar.', aberto: true },
  { caminho: 'CNTA', titulo: 'Só tenho CPF', explicacao: 'Para o autônomo (TAC). Entre cidades, você monta a Nota aqui e emite na Nota Fiscal Fácil, o aplicativo do governo.', aberto: false },
];
const vazio = { caminhoneiro: null, veiculos: [], cnta_ativa: false };
// Formato de rota.nucleo.certificado.meu_certificado (rota/nucleo/test_certificado.py).
const semCertificado = {
  emitente: null,
  certificado: null,
  certificadora: { url: 'https://certificadora.exemplo.test/a1', instrucao: 'Quando receber o arquivo .pfx e a senha, volte aqui.' },
};
const emitente = { cnpj: '11222333000181', razao_social: 'ZE DA ESTRADA TRANSPORTES', regime: '', inscricao_estadual: '', serie_cte: 1, ultimo_numero_cte: 0, serie_mdfe: 1, ultimo_numero_mdfe: 0 };
const ativo = { emitente, certificadora: null, certificado: { situacao: 'Ativo', tipo: 'A1', validade: '2027-12-23', dias_para_vencer: 365, renovar: false } };

const chamadas: { url: string; corpo?: unknown }[] = [];
function servidor(respostas: Record<string, unknown>) {
  chamadas.length = 0;
  // Formato de rota.nucleo.aparelho.meu_aparelho (rota/nucleo/test_aparelho.py); por padrão, este aparelho.
  respostas = { meu_aparelho: { chave_publica: CHAVE, pin: true, pin_travado: false }, ...respostas };
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const metodo = url.split('.').pop() as string;
    const resposta = respostas[metodo] ?? respostas[metodo.split('?')[0]];
    return { json: async () => ({ message: typeof resposta === 'function' ? resposta(chamadas.at(-1)?.corpo) : resposta }) };
  }) as unknown as typeof fetch;
}

it('mostra os dois caminhos com a explicação e o custo', async () => {
  servidor({ caminhos, listar_entidades: [], meu_cadastro: vazio, meu_certificado: semCertificado });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  expect(await screen.findByText(/15 dias grátis/)).toBeTruthy();
  expect(screen.getByText(/Para o autônomo \(TAC\)/)).toBeTruthy();
});

it('Só com CPF e com a CNTA fechada: mostra o que dá para fazer hoje e salva o cadastro', async () => {
  servidor({ caminhos, listar_entidades: ['Entidade A'], meu_cadastro: vazio, meu_certificado: semCertificado, salvar_caminhoneiro: {} });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.press(await screen.findByRole('radio', { name: 'Só tenho CPF' }));
  expect(screen.getByLabelText('RNTRC')).toBeTruthy(); // vai na Nota Fiscal Fácil
  expect(screen.getByText(/copia os dados para a Nota Fiscal Fácil/)).toBeTruthy();
  expect(screen.getByText(/A NFS-e ainda não sai por este app/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Celular'), '61988887777');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar cadastro' }));

  expect(await screen.findByText('Cadastro salvo.')).toBeTruthy();
  const envio = chamadas.find((c) => c.url.endsWith('salvar_caminhoneiro'));
  expect(envio?.corpo).toMatchObject({ caminho: 'CNTA', celular: '61988887777' });
});

it('Caminhoneiro com CNPJ manda o RNTRC e a Entidade de origem escolhida', async () => {
  servidor({ caminhos, listar_entidades: ['Entidade A'], meu_cadastro: vazio, meu_certificado: semCertificado });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.press(await screen.findByRole('radio', { name: 'Tenho CNPJ' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar o certificado depois' }));
  await fireEvent.changeText(screen.getByLabelText('RNTRC'), '123');
  await fireEvent.press(screen.getByRole('button', { name: 'Vim por uma associação ou sindicato' }));
  await fireEvent.press(await screen.findByRole('radio', { name: 'Entidade A' }));
  // A filiação é dado sensível: a autorização vem em separado e nunca marcada (#118).
  const autorizo = screen.getByRole('checkbox', { name: /Autorizo o Fechou Frete a guardar que escolhi Entidade A/ });
  expect(autorizo).not.toBeChecked();
  await fireEvent.press(autorizo);
  await fireEvent.changeText(screen.getByLabelText('Chave PIX onde recebe o frete'), 'tac@exemplo.com');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar e continuar' }));

  const envio = chamadas.find((c) => c.url.endsWith('salvar_caminhoneiro'));
  expect(envio?.corpo).toMatchObject({ caminho: 'Certificado próprio', rntrc: '123', entidade_origem: 'Entidade A', entidade_aceite: 1, pix: 'tac@exemplo.com' });
});

it('a chave PIX vem do celular ou do e-mail com um toque, e a tela mostra a chave inteira antes', async () => {
  servidor({ caminhos, listar_entidades: [], meu_cadastro: { ...vazio, aviso_email: 'ze@exemplo.com' }, meu_certificado: semCertificado });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  await fireEvent.press(await screen.findByRole('radio', { name: 'Tenho CNPJ' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar o certificado depois' }));
  expect(screen.getByLabelText('Chave PIX onde recebe o frete').props.value).toBeFalsy();
  expect(screen.getByRole('button', { name: 'ze@exemplo.com' })).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText(/celular/i), '61988887777');
  await fireEvent.press(screen.getByRole('button', { name: '(61) 98888-7777' }));
  expect(screen.getByRole('button', { name: /^Chave PIX onde recebe o frete: .*98888-?7777. Trocar$/ })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'ze@exemplo.com' })).toBeNull();
});


// Formato de rota.nucleo.cadastro.meu_cadastro (rota/nucleo/test_cadastro.py, tabela da ANTT).
const tacCnpj = { caminho: 'Certificado próprio', nome: 'Zé', celular: '61999990000', rntrc: '12345678', entidade_origem: 'Entidade A' };

it('o RNTRC preenchido é conferido na ANTT, e o digitado quando a pessoa sai do campo', async () => {
  const meu_cadastro = { caminhoneiro: tacCnpj, veiculos: [], cnta_ativa: false, aviso_rntrc: null };
  const respostas = { caminhos, listar_entidades: [], meu_cadastro, meu_certificado: ativo, conferir_rntrc: { pedido: 'p1' } };
  servidor({ ...respostas, 'resposta?pedido=p1': { resultado: { situacao: 'Confirmado', texto: 'Confirmado na ANTT agora.' } } });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  expect(await screen.findByText('Confirmado na ANTT agora.')).toBeTruthy();
  expect(screen.queryByText('Este RNTRC é o do seu CNPJ?')).toBeNull();

  servidor({ ...respostas, 'resposta?pedido=p1': { resultado: { situacao: 'Problema', texto: 'Este RNTRC não é do seu CNPJ.' } } });
  await fireEvent.press(screen.getByRole('button', { name: 'RNTRC: 12345678. Trocar' }));
  await fireEvent.changeText(screen.getByLabelText('RNTRC'), '1234567');
  await fireEvent(screen.getByLabelText('RNTRC'), 'blur');
  expect(await screen.findByText('O RNTRC tem 8 números.')).toBeTruthy();
  expect(chamadas.some((c) => c.url.endsWith('conferir_rntrc'))).toBe(false);
  await fireEvent.changeText(screen.getByLabelText('RNTRC'), '87654321');
  await fireEvent(screen.getByLabelText('RNTRC'), 'blur');
  expect(await screen.findByText('Este RNTRC não é do seu CNPJ.')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('conferir_rntrc'))?.corpo).toEqual({ rntrc: '87654321' });
});

it('a ANTT fora do ar não trava: o RNTRC fica ainda não conferido', async () => {
  servidor({ caminhos, listar_entidades: [], meu_cadastro: { caminhoneiro: tacCnpj, veiculos: [], cnta_ativa: false }, meu_certificado: ativo });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  expect(await screen.findByText('Ainda não conferido')).toBeTruthy();
});


it('Autônomo vê o aviso quando a tabela da ANTT diz que o RNTRC é de outro (54c)', async () => {
  const aviso = 'Pela tabela da ANTT, o RNTRC 012345678 não é o do seu CPF.';
  const cadastro = { ...tacCpf, aviso_rntrc: aviso, caminhoneiro: { ...tacCpf.caminhoneiro, rntrc: '012345678' } };
  servidor({ caminhos, listar_entidades: [], meu_cadastro: cadastro, meu_certificado: semCertificado });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  expect(await screen.findByText(aviso)).toBeTruthy();
});

it('Caminhoneiro com CNPJ sem certificado vê o link da certificadora e envia o .pfx com a senha', async () => {
  servidor({ caminhos, listar_entidades: [], meu_cadastro: vazio, meu_certificado: semCertificado, enviar: ativo });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.press(await screen.findByRole('radio', { name: 'Tenho CNPJ' }));
  expect(screen.getByText(/volte aqui/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Escolher o arquivo' }));
  await fireEvent.changeText(await screen.findByLabelText('Senha do certificado'), 'senha-ficticia');
  await fireEvent.press(screen.getByRole('checkbox', { name: /uso do certificado A1/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar certificado' }));

  expect(await screen.findByText(/ZE DA ESTRADA TRANSPORTES, CNPJ 11\.222\.333\/0001-81/)).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('certificado.enviar'))?.corpo).toEqual({ aceite_do_termo: 1, pfx_secret: 'MIIKpfx', password: 'senha-ficticia', chave_aparelho: CHAVE, arquivo: 'empresa.pfx' });
  expect(screen.queryByLabelText('Senha do certificado')).toBeNull();
});

it('o primeiro cadastro vai em 3 passos: certificado, conferir e caminhão com reboque', async () => {
  const mei = { ...ativo, emitente: { ...emitente, razao_social: 'ZE DA ESTRADA 11144477735' } };
  const eu = { caminho: 'Certificado próprio', nome: 'ZE DA ESTRADA', celular: '61999990000', rntrc: '12345678' };
  const cavalo = { name: 'v1', tipo: 'Tração', placa: 'ABC1D23', tara: 8000 };
  let salvo = false;
  const veiculos: object[] = [];
  const lido = () => ({ ...vazio, caminhoneiro: salvo ? eu : null, veiculos: [...veiculos] });
  servidor({
    caminhos, listar_entidades: [], meu_cadastro: lido, meu_certificado: semCertificado, enviar: mei, salvar_emitente: mei, posso_emitir: { pode: true, falta: [] },
    'cnpj?cnpj=11222333000181': { logradouro: 'Rua 1', uf: 'GO', regime: '4' },
    salvar_caminhoneiro: () => ((salvo = true), {}),
    salvar_veiculo: (v: { tipo: string }) => (veiculos.push(v.tipo === 'Tração' ? cavalo : { ...cavalo, name: 'v2', tipo: 'Reboque', placa: 'DEF4G56' }), lido()),
  });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.press(await screen.findByRole('radio', { name: 'Tenho CNPJ' }));
  expect(screen.queryByLabelText('Placa')).toBeNull(); // uma parte por vez
  expect(screen.getByText('Passo 1 de 3: Certificado')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Escolher o arquivo' }));
  await fireEvent.changeText(await screen.findByLabelText('Senha do certificado'), 'senha-ficticia');
  await fireEvent.press(screen.getByRole('checkbox', { name: /uso do certificado A1/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar certificado' }));

  expect(await screen.findByRole('button', { name: 'Nome: ZE DA ESTRADA. Trocar' })).toBeTruthy(); // do certificado, sem o CPF do MEI
  expect(await screen.findByRole('button', { name: 'Regime da empresa: MEI, segundo a Receita. Trocar' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar e continuar' }));

  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Tipo do caminhão: escolher' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Cavalo mecânico' }));
  await fireEvent.changeText(screen.getByLabelText('Placa'), 'ABC1D23');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar veículo' }));
  expect(chamadas.find((c) => c.url.endsWith('salvar_emitente'))?.corpo).toMatchObject({ regime: '4', logradouro: 'Rua 1' });
  expect(await screen.findByText('O cavalo mecânico só emite com um reboque.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Preencher à mão' }));
  expect(screen.getByRole('button', { name: 'É caminhão ou reboque: Reboque. Trocar' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar veículo' }));

  await waitFor(() => expect(screen).toHavePathname('/inicio'));
  expect(screen).toHavePathname('/inicio');
});

const pronto = {
  ...ativo, responsavel: 'ZE DA SILVA', rntrc: '12345678', inscricoes: ['101234562'],
  emitente: { ...emitente, regime: '4', inscricao_estadual: '101234562', cep: '74000000', logradouro: 'Rua 1', numero: '10', bairro: 'Centro', municipio: 'Goiânia', uf: 'GO' },
};
const noPasso2 = async (meu_certificado: unknown, mais = {}) => {
  servidor({ caminhos, listar_entidades: [], meu_cadastro: vazio, meu_certificado, ...mais });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
};

it('com tudo achado, a pessoa só digita o celular e toca na chave PIX', async () => {
  await noPasso2(pronto);
  expect(await screen.findByText('Falta só isto')).toBeTruthy();
  for (const linha of ['Nome: ZE DA SILVA', 'RNTRC: 12345678', 'Inscrição estadual: 101234562']) expect(screen.getByRole('button', { name: `${linha}. Trocar` })).toBeTruthy();
  for (const campo of ['Nome', 'RNTRC', 'Inscrição estadual', 'Rua']) expect(screen.queryByLabelText(campo)).toBeNull();
  expect(screen.queryByText(/outro programa|Alíquota/)).toBeNull();
  await fireEvent.changeText(screen.getByLabelText('Celular'), '61988887777');
  await fireEvent.press(screen.getByRole('button', { name: '11.222.333/0001-81' }));
  // O toque no valor abre a edição ali mesmo.
  await fireEvent.press(screen.getByRole('button', { name: 'Nome: ZE DA SILVA. Trocar' }));
  await fireEvent.changeText(screen.getByLabelText('Nome'), 'JOSE DA SILVA');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar e continuar' }));
  await waitFor(() => expect(chamadas.find((c) => c.url.endsWith('salvar_caminhoneiro'))?.corpo).toMatchObject({
    nome: 'JOSE DA SILVA', celular: '61988887777', rntrc: '12345678', pix: '11222333000181',
  }));
});

it('a inscrição que chega depois entra só no campo vazio, e o que a pessoa editou fica', async () => {
  const chegou = { ...pronto, emitente: { ...pronto.emitente, regime: '3' } };
  let vez = 0;
  await noPasso2(undefined, { meu_certificado: () => (vez++ ? chegou : { ...pronto, buscando: true, emitente: { ...pronto.emitente, inscricao_estadual: '' } }) });
  expect(await screen.findByText('Procurando a sua inscrição estadual na SEFAZ.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: /^Regime da empresa: MEI/ }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Simples Nacional' }));
  expect(await screen.findByRole('button', { name: 'Inscrição estadual: 101234562. Trocar' }, { timeout: 4000 })).toBeTruthy();
  expect(screen.getByRole('button', { name: /^Regime da empresa: Simples Nacional/ })).toBeTruthy();
});

it('sem achar a inscrição, a tela diz onde ela está, e "Não sei" abre o chamado para a equipe', async () => {
  await noPasso2({ ...pronto, inscricoes: [], emitente: { ...pronto.emitente, inscricao_estadual: '' } }, { abrir: { email: 'ze@exemplo.com' } });
  expect(await screen.findByLabelText('Inscrição estadual')).toBeTruthy();
  expect(screen.getByText(/qualquer nota que a sua empresa já emitiu/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Não sei a minha inscrição' }));
  expect(await screen.findByText(/A equipe procura e responde no seu e-mail/)).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('chamado.abrir'))?.corpo).toMatchObject({ texto: expect.stringContaining('inscrição estadual') });
});

it('com mais de uma inscrição ativa no estado, a pessoa escolhe a dela', async () => {
  await noPasso2({ ...pronto, inscricoes: ['101234562', '103456780'], emitente: { ...pronto.emitente, inscricao_estadual: '' } });
  await fireEvent.press(await screen.findByRole('radio', { name: '103456780' }));
  expect(screen.getByRole('button', { name: 'Inscrição estadual: 103456780. Trocar' })).toBeTruthy();
});

it('a chave de outro CNPJ ainda guardada aparece na tela do certificado', async () => {
  servidor({ caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: { ...ativo, aviso: 'O certificado do outro CNPJ também está guardado.' } });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  expect(await screen.findByText(/outro CNPJ também está guardado/)).toBeTruthy();
});

it('remover sempre pede confirmação, e com MDF-e aberto pergunta de novo antes de apagar', async () => {
  const removido = { ...ativo, certificado: { ...ativo.certificado, situacao: 'Removido', renovar: true } };
  const remover = (corpo: { confirmar: number }) => (corpo.confirmar ? removido : { confirmar: 'Você tem 1 MDF-e aberto. Remover mesmo assim?' });
  servidor({ caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: ativo, remover });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  const menuRele = jest.fn();
  const parar = ouvirCadastro(menuRele);

  await fireEvent.press(await screen.findByRole('button', { name: 'Remover certificado' }));
  expect(await screen.findByText(/A chave é apagada na hora/)).toBeTruthy();
  expect(chamadas.some((c) => c.url.endsWith('remover'))).toBe(false);
  await fireEvent.press(screen.getByRole('button', { name: 'Remover mesmo assim' }));
  expect(await screen.findByText(/1 MDF-e aberto/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Remover mesmo assim' }));

  expect(await screen.findByText(/Certificado removido/)).toBeTruthy();
  expect(chamadas.filter((c) => c.url.endsWith('remover')).map((c) => c.corpo)).toEqual([{ confirmar: 0 }, { confirmar: 1 }]);
  parar();
  expect(menuRele).toHaveBeenCalledTimes(1);
});

it('o caminhão não vem marcado; o cavalo fica sem carroceria e a UF da placa sugere a do endereço', async () => {
  const daqui = { ...ativo, emitente: { ...emitente, logradouro: 'Rua 1', uf: 'GO' } };
  servidor({ caminhos, listar_entidades: ['Entidade A'], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: daqui, salvar_veiculo: vazio });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' }));
  expect(screen.getByRole('button', { name: 'Tipo do caminhão: escolher' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Vim por uma associação ou sindicato' }));
  expect(screen.getByRole('radio', { name: 'Nenhuma' })).toBeChecked(); // quem veio sozinho não tem Entidade
  await fireEvent.press(screen.getByRole('button', { name: 'Tipo do caminhão: escolher' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Cavalo mecânico' }));
  expect(screen.getByRole('button', { name: 'Tipo da carroceria: Não se aplica. Trocar' })).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Placa'), 'ABC1D23');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar veículo' }));
  expect(chamadas.find((c) => c.url.endsWith('salvar_veiculo'))?.corpo).toMatchObject({ placa: 'ABC1D23', tp_rod: '03', tp_car: '00', uf: 'GO' });
});

it('série e último número informados vão como número', async () => {
  servidor({ caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: ativo, salvar_emitente: ativo });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Regime da empresa: escolher' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'MEI' }));
  expect(screen.queryByLabelText('Último número do CT-e')).toBeNull(); // a série é do app: só o contador mexe
  await fireEvent.press(screen.getByRole('button', { name: 'Números do contador' }));
  await fireEvent.changeText(screen.getByLabelText('Último número do CT-e'), '1.234');
  await fireEvent.changeText(screen.getByLabelText('Último número do MDF-e'), '154');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar dados do emitente' }));

  expect(await screen.findByText('Dados do emitente salvos.')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('salvar_emitente'))?.corpo).toMatchObject({ regime: '4', ultimo_numero_cte: 1234, ultimo_numero_mdfe: 154 });
});

it('Simples pergunta o regime regular do IBS e da CBS e as alíquotas efetivas; MEI não', async () => {
  // NT CT-e 2026.005 v1.02: a partir de 01/03/2027 o CRT 1 leva gIBSSN e gCBSSN, o CRT 2 só gCBSSN.
  servidor({ caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: ativo, salvar_emitente: ativo });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Regime da empresa: escolher' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'MEI' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Números do contador' }));
  expect(screen.queryByLabelText('Alíquota efetiva da CBS no Simples (%)')).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: /^Regime da empresa: .*Trocar$/ }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Simples Nacional, excesso de sublimite' }));
  expect(screen.queryByLabelText('Alíquota efetiva do IBS no Simples (%)')).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: /^Regime da empresa: .*Trocar$/ }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Simples Nacional' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Sim, optei pelo regime regular do IBS e da CBS' }));
  expect(screen.queryByLabelText('Alíquota efetiva da CBS no Simples (%)')).toBeNull();
  await fireEvent.press(screen.getByRole('radio', { name: 'Não, recolho o IBS e a CBS pelo Simples' }));
  await fireEvent.changeText(screen.getByLabelText('Alíquota efetiva do IBS no Simples (%)'), '1,5');
  await fireEvent.changeText(screen.getByLabelText('Alíquota efetiva da CBS no Simples (%)'), '2.25');
  expect(screen.getByRole('button', { name: 'Mandar para o meu contador' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar dados do emitente' }));
  expect(await screen.findByText('Dados do emitente salvos.')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('salvar_emitente'))?.corpo).toMatchObject({
    regime: '1', aliquota_ibs_simples: 1.5, aliquota_cbs_simples: 2.25,
  });
});

it('certificado ativo enviado de outro aparelho: este só lê até enviar de novo daqui', async () => {
  servidor({
    caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: ativo, enviar: ativo,
    meu_aparelho: () => ({ chave_publica: chamadas.some((c) => c.url.endsWith('enviar')) ? CHAVE : 'CHAVE-DO-CELULAR-ANTIGO', pin: true }),
  });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  expect(await screen.findByText(/Este aparelho só lê/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Escolher o arquivo' }));
  await fireEvent.changeText(await screen.findByLabelText('Senha do certificado'), 'senha-ficticia');
  await fireEvent.press(screen.getByRole('checkbox', { name: /uso do certificado A1/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar certificado' }));

  expect(await screen.findByText('Certificado conferido e guardado.')).toBeTruthy();
  expect(screen.queryByText(/Este aparelho só lê/)).toBeNull();
  expect(chamadas.find((c) => c.url.endsWith('certificado.enviar'))?.corpo).toMatchObject({ chave_aparelho: CHAVE });
});

// Formato de rota.nucleo.parceiro.meus_parceiros (rota/nucleo/test_parceiro.py).
const parceiro = { parceiro: 'Certificadora X', nome: 'Certificadora X' };
const aguardando = { aguardando: { parceiro: 'Certificadora X', cnpj: '11222333000181', titular: 'ZE DA ESTRADA TRANSPORTES', validade: '2027-12-23' }, parceiros: [parceiro] };

it('certificado enviado pela certificadora só vale depois que o titular confirma', async () => {
  let confirmado = false;
  const confirmar = () => ((confirmado = true), ativo);
  const meus_parceiros = () => (confirmado ? { aguardando: null, parceiros: [parceiro] } : aguardando);
  servidor({ caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: semCertificado, meus_parceiros, confirmar });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  const menuRele = jest.fn();
  const parar = ouvirCadastro(menuRele);

  expect(await screen.findByText(/Certificadora X enviou o certificado de ZE DA ESTRADA TRANSPORTES, CNPJ 11.222.333\/0001-81, válido até 23\/12\/2027/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Senha deste certificado'), 'senha-ficticia');
  await fireEvent.press(screen.getAllByRole('checkbox', { name: /uso do certificado A1/ })[1]);
  await fireEvent.press(screen.getByRole('button', { name: 'Confirmar certificado' }));

  expect(await screen.findByText(/A1 válido até 23\/12\/2027/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Confirmar certificado' })).toBeNull();
  expect(chamadas.find((c) => c.url.endsWith('parceiro.confirmar'))?.corpo).toEqual({ password: 'senha-ficticia', chave_aparelho: CHAVE, aceite_do_termo: 1 });
  await waitFor(() => expect(menuRele).toHaveBeenCalled());
  parar();
});

it('quem só tinha CPF e confirma o A1 da certificadora segue pelo CNPJ: salvar o cadastro não volta atrás', async () => {
  let confirmado = false;
  const confirmar = () => ((confirmado = true), ativo);
  const meu_cadastro = () => ({ ...vazio, caminhoneiro: { caminho: confirmado ? 'Certificado próprio' : 'CNTA', nome: 'Zé da Estrada' } });
  servidor({ caminhos, listar_entidades: [], meu_cadastro, meu_certificado: semCertificado, meus_parceiros: () => (confirmado ? { aguardando: null, parceiros: [parceiro] } : aguardando), confirmar });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  await fireEvent.changeText(await screen.findByLabelText('Senha deste certificado'), 'senha-ficticia');
  await fireEvent.press(screen.getAllByRole('checkbox', { name: /uso do certificado A1/ }).at(-1)!);
  await fireEvent.press(screen.getByRole('button', { name: 'Confirmar certificado' }));
  await screen.findByText(/A1 válido até 23\/12\/2027/);
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar cadastro' }));
  await waitFor(() => expect(chamadas.find((c) => c.url.endsWith('salvar_caminhoneiro'))?.corpo).toMatchObject({ caminho: 'Certificado próprio' }));
});

it('o titular tira a permissão da certificadora', async () => {
  servidor({ caminhos, listar_entidades: [], meu_cadastro: vazio, meu_certificado: semCertificado, meus_parceiros: aguardando, tirar_permissao: { aguardando: null, parceiros: [] } });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Tirar a permissão de Certificadora X' }));

  expect(chamadas.find((c) => c.url.endsWith('tirar_permissao'))?.corpo).toEqual({ parceiro: 'Certificadora X' });
  await waitFor(() => expect(screen.queryByText(/Certificadora X enviou/)).toBeNull());
});

// Formato de rota.nucleo.vinculo_paa.meu_vinculo (rota/nucleo/test_vinculo_paa.py).
const tacCpf = { caminhoneiro: { nome: 'Zé do PAA', caminho: 'CNTA' }, veiculos: [], cnta_ativa: true };
const semVinculo = { aberto: true, situacao: 'Sem vínculo', mensagem: 'Faça o vínculo com a CNTA no PES e envie aqui o arquivo de chaves para emitir.' };
const conferindo = { aberto: true, situacao: 'Chaves enviadas', mensagem: 'Ainda estamos conferindo o seu arquivo de chaves com a SVRS.', serie: 0 };

it('Autônomo envia o arquivo de chaves do PES com este aparelho e vê "conferindo"', async () => {
  // O envio cria o Emitente do CPF (vinculo_paa._meu_emitente): a tela relê e passa a pedir o endereço.
  const doCpf = { emitente: { cnpj: null, razao_social: 'Zé do PAA', serie_cte: 970 }, certificado: null, certificadora: null };
  const enviou = () => chamadas.some((c) => c.url.endsWith('vinculo_paa.enviar'));
  servidor({ caminhos, listar_entidades: [], meu_cadastro: tacCpf, meu_certificado: () => (enviou() ? doCpf : semCertificado), meu_vinculo: semVinculo, enviar: conferindo });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  expect(await screen.findByText('Vínculo com a CNTA')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Abrir o PES' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Escolher o arquivo de chaves' }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Enviar arquivo de chaves' }));

  expect(await screen.findByText(/Conferindo com a SVRS/)).toBeTruthy();
  const envio = chamadas.find((c) => c.url.endsWith('vinculo_paa.enviar'));
  expect(envio?.corpo).toEqual({ arquivo_secret: 'MIIKpfx', chave_aparelho: CHAVE });
  expect(await screen.findByText('Dados do emitente')).toBeTruthy();
});

it('Autônomo informa o endereço do emitente pela mesma porta do caminhoneiro com CNPJ', async () => {
  // Formato de meu_certificado para o autônomo (rota/nucleo/test_vinculo_paa.py): o Emitente do vínculo, sem certificado.
  const doCpf = { cnpj: null, razao_social: 'Zé do PAA', regime: '', inscricao_estadual: null, serie_cte: 970, ultimo_numero_cte: 0, serie_mdfe: 970, ultimo_numero_mdfe: 0, cep: null };
  const salvo = { emitente: { ...doCpf, logradouro: 'Rua Fictícia', cep: '74000000' }, certificado: null, certificadora: null };
  servidor({ caminhos, listar_entidades: [], meu_cadastro: tacCpf, meu_certificado: { emitente: doCpf, certificado: null, certificadora: null }, meu_vinculo: semVinculo, salvar_emitente: salvo });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  expect(await screen.findByText('Dados do emitente')).toBeTruthy();
  expect(screen.queryByText('Certificado A1')).toBeNull();
  expect(screen.queryByLabelText('Inscrição estadual')).toBeNull();
  await fireEvent.changeText(screen.getByLabelText('Rua'), 'Rua Fictícia');
  await fireEvent.changeText(screen.getByLabelText('CEP'), '74000-000');
  await fireEvent.press(screen.getByRole('radio', { name: 'Sim, optei' })); // a opção do autônomo pelo IBS e pela CBS
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar dados do emitente' }));

  expect(await screen.findByText('Dados do emitente salvos.')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('certificado.salvar_emitente'))?.corpo).toMatchObject({ logradouro: 'Rua Fictícia', cep: '74000000', regime_regular_ibscbs: 1 });
  expect(screen.getByLabelText('CEP').props.value).toBe('74000-000');
});

it('ao MEI a tela diz o que muda em 2027 e não pergunta do Simples', async () => {
  const mei = { ...ativo, emitente: { ...ativo.emitente, regime: '4' } };
  servidor({ caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: mei });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  expect(await screen.findByText(/A partir de 01\/01\/2027, o MEI emite nota em todo frete/)).toBeTruthy();
  expect(screen.queryByText('Optou pelo regime regular do IBS e da CBS?')).toBeNull();
});

it('Caminhoneiro com CNPJ também informa o endereço junto com os dados do emitente', async () => {
  servidor({ caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: ativo, salvar_emitente: ativo });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.changeText(await screen.findByLabelText('Cidade'), 'Goiânia');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar dados do emitente' }));

  expect(await screen.findByText('Dados do emitente salvos.')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('salvar_emitente'))?.corpo).toEqual({ municipio: 'Goiânia', uf: 'GO' }); // só o que mudou: o que a busca gravou no servidor fica
});

it('com a CNTA fechada o autônomo não vê o envio do arquivo de chaves', async () => {
  servidor({ caminhos, listar_entidades: [], meu_cadastro: { ...tacCpf, cnta_ativa: false }, meu_certificado: semCertificado, meu_vinculo: semVinculo });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  expect(await screen.findByText(/Para o autônomo \(TAC\)/)).toBeTruthy();
  expect(screen.queryByText('Vínculo com a CNTA')).toBeNull();
});

it('guarda a apólice própria do seguro da carga e mostra a salva (#85)', async () => {
  // Formato de rota.nucleo.cadastro.salvar_apolice (rota/emissor/test_seguro.py).
  const guardada = { seguradora: 'SEGURADORA DO TAC', seguradora_cnpj: '55666777000181', apolice: 'APOL-TAC' };
  const comCaminhoneiro = { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } };
  servidor({ caminhos, listar_entidades: [], meu_cadastro: comCaminhoneiro, meu_certificado: ativo, salvar_apolice: { ...comCaminhoneiro, apolice: guardada } });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.changeText(await screen.findByLabelText('Seguradora'), 'SEGURADORA DO TAC');
  await fireEvent.changeText(screen.getByLabelText('CNPJ da seguradora'), '55.666.777/0001-81');
  await fireEvent.changeText(screen.getByLabelText('Número da apólice'), 'APOL-TAC');
  expect(screen.queryByRole('button', { name: 'Remover apólice' })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar apólice' }));

  expect(await screen.findByText('Apólice salva.')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('salvar_apolice'))?.corpo).toEqual({ ...guardada, seguradora_cnpj: '55666777000181' });
  expect(screen.getByLabelText('CNPJ da seguradora').props.value).toBe('55.666.777/0001-81');
  expect(screen.getByRole('button', { name: 'Remover apólice' })).toBeTruthy();
});

it('o primeiro certificado não pede PIN', async () => {
  servidor({
    caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: semCertificado, enviar: ativo,
    meu_aparelho: { chave_publica: null, pin: false, pin_travado: false },
  });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Escolher o arquivo' }));
  await fireEvent.changeText(await screen.findByLabelText('Senha do certificado'), 'senha-ficticia');
  expect(screen.queryByText(/PIN/)).toBeNull();
  await fireEvent.press(screen.getByRole('checkbox', { name: /uso do certificado A1/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar certificado' }));
  expect(await screen.findByText('Certificado conferido e guardado.')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('certificado.enviar'))?.corpo).toEqual(expect.objectContaining({ chave_aparelho: CHAVE }));
  expect(chamadas.find((c) => c.url.endsWith('certificado.enviar'))?.corpo).not.toHaveProperty('pin_secret');
});

it('aparelho novo de quem acabou de entrar passa a emitir com um toque', async () => {
  const registrado = () => chamadas.some((c) => c.url.endsWith('emitir_por_este'));
  servidor({
    caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: ativo,
    meu_aparelho: () => ({ chave_publica: registrado() ? CHAVE : 'CHAVE-DO-CELULAR-ANTIGO', pin: false, pede_codigo: false, pin_travado: false }),
    emitir_por_este: { chave_publica: CHAVE, pin: false, pede_codigo: false, pin_travado: false },
  });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Emitir por este aparelho' }));
  await waitFor(() => expect(screen.queryByText(/Este aparelho só lê/)).toBeNull());
  expect(chamadas.find((c) => c.url.endsWith('emitir_por_este'))?.corpo).toEqual({ chave_aparelho: CHAVE });
});

it('com o PIN ligado, aparelho novo volta a emitir com o código do e-mail e o PIN', async () => {
  const registrado = () => chamadas.some((c) => c.url.endsWith('emitir_por_este'));
  servidor({
    caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: ativo,
    meu_aparelho: () => ({ chave_publica: registrado() ? CHAVE : 'CHAVE-DO-CELULAR-ANTIGO', pin: true, pede_codigo: true, pin_travado: false }),
    pedir_codigo: { enviado: true, destino: 'z***@exemplo.com' },
    emitir_por_este: { chave_publica: CHAVE, pin: true, pin_travado: false },
  });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Mandar código ao e-mail' }));
  expect(await screen.findByText(/Mandamos o código para z\*\*\*@exemplo.com/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Código do e-mail'), '123456');
  await fireEvent.changeText(screen.getByLabelText('Seu PIN'), '481729');
  await fireEvent.press(screen.getByRole('button', { name: 'Emitir por este aparelho' }));

  await waitFor(() => expect(screen.queryByText(/Este aparelho só lê/)).toBeNull());
  expect(chamadas.find((c) => c.url.endsWith('pedir_codigo'))?.corpo).toEqual({ chave_aparelho: CHAVE });
  expect(chamadas.find((c) => c.url.endsWith('emitir_por_este'))?.corpo).toEqual({ codigo: '123456', pin_secret: '481729', chave_aparelho: CHAVE });
});

it('PIN travado: o caminho é reenviar o certificado', async () => {
  servidor({
    caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: ativo,
    meu_aparelho: { chave_publica: 'CHAVE-DO-CELULAR-ANTIGO', pin: true, pin_travado: true },
  });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  expect(await screen.findByText(/O PIN foi errado 5 vezes/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Mandar código ao e-mail' })).toBeNull();
  expect(screen.getByRole('button', { name: 'Enviar certificado' })).toBeTruthy();
});

// Formato de rota.emissor.suspensao.minha_suspensao e recorrer (rota/emissor/test_suspensao.py).
const suspensa = {
  motivo: 'Uso em desacordo com o termo do PAA', descricao: 'Fato fictício do teste', situacao: 'Suspenso', recurso_ate: '2026-12-31',
  recurso: null, decidir_ate: null, decisao: null, pode_recorrer: true,
};
const emRecurso = { ...suspensa, situacao: 'Em recurso', recurso: 'Tenho os contratos.', decidir_ate: '2027-01-07', pode_recorrer: false };

it('Autônomo suspenso vê o motivo, não vê o envio de chaves e recorre em até 7 dias', async () => {
  const suspenso = { aberto: true, situacao: 'Suspenso', mensagem: 'A CNTA suspendeu a sua emissão: uso em desacordo com o termo do paa.', serie: 971 };
  servidor({ caminhos, listar_entidades: [], meu_cadastro: tacCpf, meu_certificado: semCertificado, meu_vinculo: suspenso, minha_suspensao: { suspensao: suspensa }, recorrer: { suspensao: emRecurso } });
  await renderRouter('./src/app', { initialUrl: '/documentos' });

  expect(await screen.findByText('Emissão suspensa')).toBeTruthy();
  expect(screen.getByText(/Encerrar MDF-e, cancelar, fazer carta de correção e incluir condutor continuam liberados/)).toBeTruthy();
  expect(screen.getByText('Você pode recorrer até 31/12/2026.')).toBeTruthy();
  expect(await screen.findByText(/A CNTA suspendeu a sua emissão/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Enviar arquivo de chaves' })).toBeNull();

  await fireEvent.changeText(screen.getByLabelText('Seu recurso'), 'Tenho os contratos.');
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar recurso' }));

  expect(await screen.findByText('Recurso enviado. A plataforma decide até 07/01/2027.')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('suspensao.recorrer'))?.corpo).toEqual({ texto: 'Tenho os contratos.' });
  expect(screen.queryByRole('button', { name: 'Enviar recurso' })).toBeNull();
});

it('no site de teste, o aviso é informação, e a senha errada aparece junto do botão de enviar', async () => {
  const teste = 'Este é um site de teste. A chave fica cifrada.';
  servidor({ caminhos, listar_entidades: [], meu_cadastro: vazio, meu_certificado: { ...semCertificado, teste } });
  const responde = globalThis.fetch;
  globalThis.fetch = ((url: string, init?: RequestInit) =>
    url.endsWith('certificado.enviar')
      ? Promise.resolve({ json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: 'Senha errada ou arquivo que não é um certificado A1 (.pfx).' })]) }) })
      : responde(url, init)) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/documentos?ver=certificado' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Escolher o arquivo' }));
  expect(screen.getByRole('status', { name: new RegExp(teste) })).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Senha do certificado'), 'outra');
  await fireEvent.press(screen.getByRole('checkbox', { name: /uso do certificado A1/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar certificado' }));
  expect(await screen.findByRole('alert', { name: /Senha errada/ })).toBeTruthy();
  const tela = JSON.stringify(screen.toJSON());
  expect(tela.indexOf('Senha errada')).toBeGreaterThan(tela.indexOf('Li o Termo de guarda')); // depois da última caixa, junto do botão
});

it('a alíquota do Simples que o servidor guarda como 0 aparece vazia', async () => {
  const zerado = { ...ativo, emitente: { ...emitente, regime: '1', aliquota_simples: 0, aliquota_ibs_simples: 0, aliquota_cbs_simples: 0 } };
  servidor({ caminhos, listar_entidades: [], meu_cadastro: { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } }, meu_certificado: zerado });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Números do contador' }));
  for (const qual of ['do Simples', 'do IBS no Simples', 'da CBS no Simples']) expect(await screen.findByLabelText(`Alíquota efetiva ${qual} (%)`)).toHaveProp('value', '');
});

it('a inscrição estadual que não fecha avisa enquanto a pessoa preenche, e não trava o salvar', async () => {
  const aviso = 'Confira o número: 101234563 não fecha com a regra do estado (GO).';
  servidor({
    caminhos, listar_entidades: [], meu_cadastro: vazio, salvar_emitente: ativo,
    meu_certificado: { ...ativo, emitente: { ...emitente, regime: '3', uf: 'GO', logradouro: 'Rua 1' } }, conferir_inscricao: { aviso },
  });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  await fireEvent.changeText(await screen.findByLabelText('Inscrição estadual'), '101234563');
  expect(await screen.findByText(aviso, {}, { timeout: 3000 })).toBeTruthy();
  expect(chamadas.find((c) => c.url.includes('conferir_inscricao'))?.url).toContain('uf=GO&ie=101234563');
  expect(chamadas.some((c) => c.url.endsWith('salvar_emitente') || c.url.endsWith('salvar_caminhoneiro'))).toBe(false);
});

it('o erro do cadastro some quando a pessoa preenche o que faltava', async () => {
  servidor({ caminhos, listar_entidades: [], meu_cadastro: vazio, meu_certificado: ativo });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  const celular = await screen.findByLabelText('Celular');
  globalThis.fetch = jest.fn(async () => ({ ok: false, status: 417, json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: 'Informe o celular e o RNTRC.' })]) }) })) as unknown as typeof fetch;
  await fireEvent.press(screen.getByRole('button', { name: /^Salvar (cadastro|e continuar)$/ }));
  expect(await screen.findByText('Informe o celular e o RNTRC.')).toBeTruthy();
  await fireEvent.changeText(celular, '61988887777');
  expect(screen.queryByText('Informe o celular e o RNTRC.')).toBeNull();
});

describe('cadastro guiado interrompido', () => {
  const guardado = new Map<string, string>();
  beforeAll(() => Object.assign(globalThis, { localStorage: { getItem: (k: string) => guardado.get(k) ?? null, setItem: (k: string, v: string) => void guardado.set(k, v), removeItem: (k: string) => void guardado.delete(k) } }));
  afterAll(() => Reflect.deleteProperty(globalThis, 'localStorage'));
  const abrir = async (veiculos: object[], endereco = '/documentos') => {
    servidor({
      caminhos, listar_entidades: [], meu_certificado: ativo,
      meu_cadastro: { caminhoneiro: { name: 'CAM-1', nome: 'ZE', celular: '61988887777', rntrc: '12345678', caminho: 'Certificado próprio' }, veiculos, cnta_ativa: false },
    });
    await renderRouter('./src/app', { initialUrl: endereco });
  };
  const truck = { name: 'V1', tipo: 'Tração', placa: 'ABC1D23', tara: 8500, tp_rod: '01' };

  it('vindo da Nota, abre no certificado que ficou para depois, e salvar volta para a Nota', async () => {
    guardado.set('cadastro-aberto', 'CAM-1');
    const cadastro = { caminhoneiro: { name: 'CAM-1', nome: 'ZE', celular: '61988887777', rntrc: '12345678', caminho: 'Certificado próprio' }, veiculos: [truck], cnta_ativa: false };
    servidor({
      caminhos, listar_entidades: [], meu_certificado: semCertificado, meu_cadastro: cadastro, enviar: ativo, salvar_emitente: ativo, salvar_caminhoneiro: {},
      posso_emitir: { pode: false, falta: ['estado'], caminho: 'Certificado próprio' },
    });
    await renderRouter('./src/app', { initialUrl: '/documentos?volta=1' });
    expect(await screen.findByRole('heading', { name: 'Passo 1 de 3: Certificado' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /terminar/i })).toBeNull();
    await fireEvent.press(screen.getByRole('button', { name: 'Escolher o arquivo' }));
    await fireEvent.changeText(await screen.findByLabelText('Senha do certificado'), 'senha-ficticia');
    await fireEvent.press(screen.getByRole('checkbox', { name: /uso do certificado A1/ }));
    await fireEvent.press(screen.getByRole('button', { name: 'Enviar certificado' }));
    await fireEvent.press(await screen.findByRole('button', { name: 'Salvar e continuar' }));
    await waitFor(() => expect(screen).toHavePathname('/nota'));
  });

  it('vindo da Nota com o certificado em dia, abre nos dados do emitente', async () => {
    guardado.set('cadastro-aberto', 'CAM-1');
    await abrir([truck], '/documentos?volta=1');
    expect(await screen.findByRole('heading', { name: /^Passo 2 de 3/ })).toBeTruthy();
  });

  it('reabre no passo do caminhão até ter um; o seguro fica para a primeira viagem que pedir', async () => {
    guardado.set('cadastro-aberto', 'CAM-1');
    await abrir([]);
    expect(await screen.findByRole('heading', { name: 'Passo 3 de 3: Caminhão' })).toBeTruthy();
    await abrir([truck]);
    expect(await screen.findByRole('heading', { name: 'Documentos' })).toBeTruthy();
    expect(screen.queryByText(/^Passo/)).toBeNull();
  });

  it('do Início, sem o caminhão, abre no passo dele, e a recusa da placa aparece junto do botão', async () => {
    await abrir([], '/documentos?passo=3');
    expect(await screen.findByRole('heading', { name: 'Passo 3 de 3: Caminhão' })).toBeTruthy();
    await fireEvent.press(screen.getByRole('button', { name: 'Preencher à mão' }));
    globalThis.fetch = jest.fn(async () => ({ ok: false, status: 417, json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: 'Placa inválida.' })]) }) })) as unknown as typeof fetch;
    await fireEvent.press(screen.getByRole('button', { name: 'Salvar veículo' }));
    const vista = JSON.stringify(screen.toJSON());
    expect(vista.match(/Placa inválida\./g)).toHaveLength(1);
    expect(vista.indexOf('Placa inválida.')).toBeGreaterThan(vista.indexOf('Estado da placa')); // embaixo do formulário, não no topo
  });
});

describe('certificado trocado por um de outro CNPJ, vindo da Nota', () => {
  const cadastro = { caminhoneiro: { name: 'CAM-1', nome: 'ZE', celular: '61988887777', rntrc: '12345678', caminho: 'Certificado próprio' }, veiculos: [], cnta_ativa: false };
  const semCadastro = { pode: false, falta: ['emitente'], caminho: 'Certificado próprio' };
  const respostas = { caminhos, listar_entidades: [], meu_certificado: ativo, meu_cadastro: cadastro, salvar_emitente: ativo, salvar_caminhoneiro: {} };

  it('abre só nos dados do emitente, fica se ainda falta algo, e salvar volta para a Nota', async () => {
    servidor({ ...respostas, posso_emitir: semCadastro });
    await renderRouter('./src/app', { initialUrl: '/documentos?volta=1' });
    await fireEvent.changeText(await screen.findByLabelText('Inscrição estadual'), '103456780');
    expect(screen.getByText(/CNPJ 11\.222\.333\/0001-81/)).toBeTruthy(); // de qual CNPJ são os dados
    expect(screen.queryByRole('button', { name: 'Salvar cadastro' })).toBeNull();
    expect(screen.queryByText('Certificado A1')).toBeNull();
    await fireEvent.press(screen.getByRole('button', { name: 'Salvar dados do emitente' }));
    expect(await screen.findByText('Salvo, mas ainda falta o regime, a inscrição estadual ou o endereço.')).toBeTruthy();
    expect(screen).toHavePathname('/documentos');

    servidor({ ...respostas, posso_emitir: { ...semCadastro, falta: ['estado'] } });
    await fireEvent.changeText(screen.getByLabelText('Inscrição estadual'), '103456781');
    await fireEvent.press(screen.getByRole('button', { name: 'Salvar dados do emitente' }));
    await waitFor(() => expect(screen).toHavePathname('/nota'));
    expect(chamadas.find((c) => c.url.endsWith('salvar_emitente'))?.corpo).toMatchObject({ inscricao_estadual: '103456781' });
  });

  it('na página inteira, Salvar cadastro também guarda os dados do emitente já digitados', async () => {
    servidor({ ...respostas, posso_emitir: { ...semCadastro, falta: [] } });
    await renderRouter('./src/app', { initialUrl: '/documentos?volta=corrigir' });
    await fireEvent.changeText(await screen.findByLabelText('Inscrição estadual'), '103456780');
    await fireEvent.press(screen.getByRole('button', { name: 'Salvar cadastro' }));
    await waitFor(() => expect(screen).toHavePathname('/nota'));
    expect(chamadas.find((c) => c.url.endsWith('salvar_emitente'))?.corpo).toMatchObject({ inscricao_estadual: '103456780' });
  });

  it('na página inteira, salvar o emitente não sai da tela: o cadastro digitado e não salvo fica', async () => {
    servidor({ ...respostas, posso_emitir: { ...semCadastro, falta: [] } });
    await renderRouter('./src/app', { initialUrl: '/documentos?volta=1' });
    await fireEvent.press(await screen.findByRole('button', { name: 'RNTRC: 12345678. Trocar' }));
    await fireEvent.changeText(await screen.findByLabelText('RNTRC'), '87654321');
    await fireEvent.press(screen.getByRole('button', { name: 'Salvar dados do emitente' }));
    expect(await screen.findByText('Dados do emitente salvos.')).toBeTruthy();
    expect(screen).toHavePathname('/documentos');
    expect(screen.getByLabelText('RNTRC').props.value).toBe('87654321');
  });

  it('falta o RNTRC e o emitente: salvar o RNTRC leva aos dados do emitente', async () => {
    servidor({ ...respostas, posso_emitir: semCadastro });
    await renderRouter('./src/app', { initialUrl: '/documentos?volta=1&ver=rntrc' });
    await fireEvent.press(await screen.findByRole('button', { name: 'Salvar cadastro' }));
    expect(await screen.findByRole('button', { name: 'Salvar dados do emitente' })).toBeTruthy();
    expect(chamadas.some((c) => c.url.endsWith('salvar_emitente'))).toBe(false); // o que não estava na tela não é salvo
  });
});

describe('o link Dados do emitente, em Início e em Eu', () => {
  const caminhoneiro = { name: 'CAM-1', nome: 'ZE', celular: '61988887777', rntrc: '12345678', caminho: 'Certificado próprio' };
  const respostas = {
    caminhos, listar_entidades: [], meu_certificado: ativo, meu_cadastro: { caminhoneiro, veiculos: [], cnta_ativa: false },
    posso_emitir: { pode: false, falta: ['emitente'], caminho: 'Certificado próprio', certificado: null, liberacao: null, aparelho: null },
  };

  it.each(['/inicio', '/eu'])('de %s, abre só o bloco do emitente', async (tela) => {
    servidor(respostas);
    await renderRouter('./src/app', { initialUrl: tela });
    const links = await screen.findAllByRole('link', { name: /^Dados do emitente/ });
    for (const link of links) expect(link).toHaveProp('href', '/documentos?ver=emitente');
    await fireEvent.press(links[0]);
    expect(await screen.findByRole('button', { name: 'Salvar dados do emitente' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Salvar cadastro' })).toBeNull();
  });

  it('no primeiro acesso, sem o cadastro, cai nos 3 passos e segue neles', async () => {
    let salvo = false;
    const lido = () => ({ ...vazio, caminhoneiro: salvo ? caminhoneiro : null });
    servidor({ ...respostas, meu_cadastro: lido, salvar_emitente: ativo, salvar_caminhoneiro: () => ((salvo = true), {}) });
    await renderRouter('./src/app', { initialUrl: '/documentos?ver=emitente' });
    expect(await screen.findByRole('heading', { name: /^Passo 2 de 3/ })).toBeTruthy();
    await fireEvent.press(screen.getByRole('button', { name: 'Salvar e continuar' }));
    expect(await screen.findByRole('heading', { name: /^Passo 3 de 3/ })).toBeTruthy();
  });

  it.each([
    ['sem certificado', caminhoneiro, semCertificado],
    ['só com CPF', { ...caminhoneiro, caminho: 'CNTA' }, { ...ativo, emitente: { ...emitente, cnpj: undefined } }],
  ])('%s, abre a página inteira, e não uma tela vazia', async (_, quem, meu_certificado) => {
    servidor({ ...respostas, meu_cadastro: { caminhoneiro: quem, veiculos: [], cnta_ativa: false }, meu_certificado });
    await renderRouter('./src/app', { initialUrl: '/documentos?ver=emitente' });
    expect(await screen.findByRole('button', { name: 'Salvar cadastro' })).toBeTruthy();
  });
});

it('em Documentos a seguradora se escolhe pelo nome, e a apólice se salva com o CNPJ dela', async () => {
  esquecerSeguradoras();
  const comCaminhoneiro = { ...vazio, caminhoneiro: { caminho: 'Certificado próprio' } };
  servidor({ caminhos, listar_entidades: [], meu_cadastro: comCaminhoneiro, meu_certificado: ativo, seguradoras: [{ cnpj: '61550141000172', nome: 'Yelum', razao_social: 'YELUM SEGUROS S.A', nomes_antigos: 'Liberty Seguros' }], salvar_apolice: comCaminhoneiro });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  await fireEvent.changeText(await screen.findByLabelText('Seguradora'), 'Yelum');
  await fireEvent.press(await screen.findByRole('button', { name: 'Yelum YELUM SEGUROS S.A' }));
  await screen.findByRole('button', { name: /^Seguradora: YELUM SEGUROS S.A, CNPJ/ });
  await fireEvent.changeText(screen.getByLabelText('Número da apólice'), 'APOL-1');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar apólice' }));
  expect(await screen.findByText('Apólice salva.')).toBeTruthy();
  expect(chamadas.find((c) => c.url.endsWith('salvar_apolice'))?.corpo).toEqual({ seguradora: 'YELUM SEGUROS S.A', seguradora_cnpj: '61550141000172', apolice: 'APOL-1' });
});

it('remover o veículo pergunta antes', async () => {
  const veiculo = { name: 'V1', placa: 'ABC1D23', tipo: 'Tração', tara: 8000, uf: 'GO' };
  const com = { ...vazio, caminhoneiro: { rntrc: '12345678' }, veiculos: [veiculo] };
  servidor({ caminhos, listar_entidades: [], meu_cadastro: com, meu_certificado: ativo, remover_veiculo: { ...com, veiculos: [] } });
  await renderRouter('./src/app', { initialUrl: '/documentos?ver=caminhao' });

  await fireEvent.press(await screen.findByRole('button', { name: /^Remover ABC/ }));
  expect(chamadas.some((c) => c.url.endsWith('remover_veiculo'))).toBe(false);
  await fireEvent.press(await screen.findByRole('button', { name: 'Sim, confirmar' }));
  await waitFor(() => expect(chamadas.find((c) => c.url.endsWith('remover_veiculo'))?.corpo).toEqual({ nome: 'V1' }));
});

describe('MEI ou Empresa: o CNPJ decide', () => {
  const empresa = { name: 'e1', cnpj: emitente.cnpj, razao_social: emitente.razao_social, rntrc: '12345678' };
  const gestor = { empresa, eu: { membro: 'g1', papel: 'Gestor', pode_emitir: 1 }, veiculos: [], motoristas: [], convites: [] };
  const abrir = async (minha: unknown, resposta: unknown) => {
    jest.useFakeTimers();
    servidor({ caminhos, listar_entidades: [], meu_cadastro: vazio, meu_certificado: { ...ativo, decidindo: true }, minha });
    await renderRouter('./src/app', { initialUrl: '/documentos' });
    expect(await screen.findByRole('status', { name: /Buscando os dados do seu CNPJ na Receita/ })).toBeTruthy();
    expect(screen.queryByRole('radio')).toBeNull(); // ninguém responde se tem motoristas
    servidor({ caminhos, listar_entidades: [], meu_cadastro: vazio, meu_certificado: resposta, minha });
  };
  afterEach(() => jest.useRealTimers());

  it('o CNPJ que não é de MEI segue na Empresa, sem pergunta', async () => {
    await abrir(gestor, { ...ativo, decidindo: false });
    await act(async () => void (await jest.advanceTimersByTimeAsync(2500)));
    await waitFor(() => expect(screen).toHavePathnameWithParams('/empresa?ver=dados'));
  });

  it('o MEI segue no passo 2, sem nada sobre motoristas', async () => {
    await abrir({ empresa: null, convites: [] }, { ...ativo, decidindo: false });
    await act(async () => void (await jest.advanceTimersByTimeAsync(2500)));
    expect(await screen.findByRole('heading', { name: /^Passo 2 de 3/ })).toBeTruthy();
    expect(screen.queryByText(/motorista/i)).toBeNull();
  });

  it('sem resposta da Receita, a tela não prende: segue como MEI', async () => {
    await abrir({ empresa: null, convites: [] }, { ...ativo, decidindo: true });
    for (let i = 0; i < 25; i++) await act(async () => void (await jest.advanceTimersByTimeAsync(2000)));
    expect(await screen.findByRole('heading', { name: /^Passo 2 de 3/ })).toBeTruthy();
  });
});
