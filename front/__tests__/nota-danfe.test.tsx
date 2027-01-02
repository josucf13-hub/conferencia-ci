import { fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

import { chave } from '../src/formatos';
import { esquecerSeguradoras } from '../src/lista-oficial';

// Leitura da DANFE na tela Criar nota (#56). A câmera (ZXing) tem teste próprio em danfe.test.ts.
jest.mock('expo-document-picker', () => ({
  // Como o seletor da web devolve: o arquivo lido como data URL.
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'danfe.pdf', uri: 'blob:x', base64: 'data:application/pdf;base64,JVBERi0x' }] }),
}));
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({}) }));

const CHAVE = '35261211222333000181550010000012341876543218';
// Formato de rota.emissor.danfe.ler_arquivo (rota/emissor/test_danfe.py), DANFE com modalidade 1.
const lida = {
  chave: CHAVE,
  remetente: { nome: 'ATACADO FICTICIO LTDA', documento: '11222333000181', ie: '110042490114' },
  destinatario: { nome: 'MERCADO DESTINO LTDA', documento: '44555666000181', logradouro: 'RUA DAS FLORES', numero: '100', complemento: null, bairro: 'CENTRO', cep: '74000000', municipio: 'GOIANIA', uf: 'GO', ie: null },
  transportador: {}, modalidade: '1', valor_carga: 3030, peso: 1500.5, produto: 'ARROZ TIPO 2 SACO 50KG', ncm: '10063021',
  itens: [], origem: 'texto',
  conferencia: { chave: CHAVE, erro: null, outra_nota: 'NOTA-9', aviso: 'Esta NF-e já está na Nota NOTA-9.' },
  sugestao: { subcontratacao: false, toma: '3', motivo: 'Pela DANFE, quem paga o frete é o destinatário.' },
};

const corpos: Record<string, Record<string, unknown>> = {};
function servidor(respostas: Record<string, unknown>) {
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    corpos[metodo] = init?.body ? JSON.parse(init.body) : undefined;
    return { json: async () => ({ message: respostas[metodo] }) };
  }) as unknown as typeof fetch;
}

const participantes = [
  { papel: 'Remetente', nome: 'ATACADO FICTICIO LTDA', documento: '11222333000181' },
  { papel: 'Destinatário', nome: 'MERCADO DESTINO LTDA', documento: '44555666000181', municipio: 'GOIANIA' },
];
// Como rota.emissor.emissao.salvar devolve: os campos guardados, o que falta e onde.
const guardada = { name: 'NOTA-1', situacao: 'Rascunho', documentos: [], participantes, nfes: [{ chave: CHAVE }], toma: '3', produto: 'ARROZ TIPO 2 SACO 50KG', ncm: '10063021', valor_carga: 3030, peso: 1500.5 };
const lerDanfe = async () => {
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar o arquivo da nota (XML ou PDF)' }));
  expect(corpos.ler_arquivo).toEqual({ arquivo: 'data:application/pdf;base64,JVBERi0x' });
  expect(await screen.findByText(/já está na Nota NOTA-9\. Pela DANFE, quem paga.*Confira os campos/)).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Abrir a outra Nota' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Continuar' }));
};

it('depois do PDF da DANFE, a tela pergunta só o que o servidor diz que falta', async () => {
  const pendencias = ['o valor do frete', 'o CIOT (12 números) e o CPF ou CNPJ de quem o gerou', 'o destinatário (documento, nome e endereço)', 'o reboque'];
  servidor({
    ler_arquivo: lida,
    salvar: {
      ...guardada, pendencias,
      campos_com_erro: [
        { campo: 'valor_frete', texto: pendencias[0] }, { campo: 'ciot', texto: pendencias[1] }, { campo: 'ciot_documento', texto: pendencias[1] },
        { campo: 'destinatario.bairro', texto: pendencias[2] }, { campo: 'reboques', texto: pendencias[3] },
      ],
    },
  });
  await lerDanfe();

  expect(corpos.salvar).toMatchObject({ toma: '3', produto: 'ARROZ TIPO 2 SACO 50KG', ncm: '10063021', valor_carga: 3030, peso: 1500.5, nfes: [{ chave: CHAVE }], participantes });
  expect(await screen.findByRole('heading', { name: 'Falta só isto' })).toBeTruthy();
  for (const rotulo of ['Valor do frete que você recebe (R$)', 'CIOT', 'CPF ou CNPJ de quem gerou o CIOT', 'Bairro do destinatário']) expect(screen.getByLabelText(rotulo)).toBeTruthy();
  for (const rotulo of ['Produto', 'Nome do destinatário', 'Nome do remetente', 'NCM']) expect(screen.queryByLabelText(rotulo)).toBeNull();
  expect(screen.queryByText(/Falta o valor do frete/)).toBeNull(); // campo vazio não abre em vermelho
  expect(screen.getAllByText('Destinatário', { exact: true })).toHaveLength(2); // o cartão do endereço e quem paga, já marcado pela DANFE

  await fireEvent.changeText(screen.getByLabelText('Valor do frete que você recebe (R$)'), '4500');
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(corpos.salvar).toMatchObject({ nota: 'NOTA-1', valor_frete: 4500, produto: 'ARROZ TIPO 2 SACO 50KG' });
  expect(await screen.findByText('• o reboque')).toBeTruthy(); // o que esta tela não tem aparece no Conferir
});

it('Ver tudo abre o formulário inteiro com o que a DANFE trouxe e o que já foi digitado', async () => {
  servidor({ ler_arquivo: lida, salvar: { ...guardada, pendencias: ['o valor do frete'], campos_com_erro: [{ campo: 'valor_frete', texto: 'o valor do frete' }] } });
  await lerDanfe();
  await fireEvent.changeText(await screen.findByLabelText('Valor do frete que você recebe (R$)'), '4500');
  await fireEvent.press(screen.getByRole('button', { name: 'Ver tudo' }));

  expect(screen.getByLabelText('Valor do frete que você recebe (R$)').props.value).toBe('4.500,00');
  expect(screen.getByLabelText('Chaves das NF-e (uma por linha)').props.value).toBe(chave(CHAVE));
  expect(screen.getByLabelText('Nome do destinatário').props.value).toBe('MERCADO DESTINO LTDA');
  expect(screen.getByLabelText('Peso (kg)').props.value).toBe('1.500,5');
  expect(screen.getByRole('radio', { name: 'Destinatário' })).toBeChecked();
  expect(screen.queryByLabelText(/Carga sem NF-e/)).toBeNull();
});

it('o CNPJ que na Receita é de outra empresa avisa no Conferir, sem trocar o nome da DANFE', async () => {
  servidor({ ler_arquivo: lida, salvar: { ...guardada, pendencias: [] }, cnpj: { nome: 'OUTRA EMPRESA SA', municipio: 'Goiânia', uf: 'GO' } });
  await lerDanfe();
  expect(await screen.findByText('Destinatário: Na Receita, o CNPJ é de OUTRA EMPRESA SA. Na DANFE está MERCADO DESTINO LTDA.')).toBeTruthy();
  expect(corpos.salvar).toMatchObject({ participantes });
  // Valor, peso, produto e destinatário não têm conferência de fora: ficam juntos, em destaque, antes do Emitir.
  const quadro = screen.getByText('Compare com a DANFE. Só você consegue conferir isto:').parent!.parent!;
  for (const rotulo of ['Para', 'O que vai', 'Peso, em kg', 'Valor da carga']) expect(within(quadro).getByRole('button', { name: `Corrigir ${rotulo}` })).toBeTruthy();
});

it('sem NF-e a carga vai como declaração, com a descrição', async () => {
  servidor({ salvar: { name: 'NOTA-2', situacao: 'Rascunho', pendencias: [], documentos: [], participantes: [], nfes: [] } });
  await renderRouter('./src/app', { initialUrl: '/nota' });

  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' })); // a Nota nova começa pela DANFE
  await fireEvent.changeText(screen.getByLabelText(/Carga sem NF-e/), 'MUDANCA RESIDENCIAL: MOVEIS E CAIXAS');
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(corpos.salvar).toMatchObject({ declaracao: 'MUDANCA RESIDENCIAL: MOVEIS E CAIXAS', nfes: [] });
});

it('o endereço que a DANFE não trouxe vem pelo CEP, e o frete dela é só sugestão, com a origem escrita', async () => {
  const falta = { campo: 'valor_frete', texto: 'o valor do frete' };
  servidor({
    ler_arquivo: { ...lida, valor_frete: 1250.5, remetente: { ...lida.remetente, cep: '01000000' } },
    cep: { cep: '01000000', logradouro: 'Avenida das Indústrias', bairro: 'Distrito Industrial', municipio: 'São Paulo', uf: 'SP' },
    salvar: { ...guardada, pendencias: [falta.texto], campos_com_erro: [falta] },
  });
  await lerDanfe();

  expect(corpos.salvar).toMatchObject({ origem_municipio: 'São Paulo', origem_uf: 'SP', cep_carga: '01000000' });
  expect((corpos.salvar.participantes as object[])[0]).toMatchObject({ papel: 'Remetente', logradouro: 'Avenida das Indústrias', municipio: 'São Paulo', uf: 'SP' });
  expect(corpos.salvar.valor_frete).toBeUndefined(); // o frete da DANFE pode não ser o que o caminhoneiro recebe

  const frete = await screen.findByLabelText('Valor do frete que você recebe (R$)');
  expect(frete.props.value ?? '').toBe('');
  expect(screen.getByText(/^Veio da DANFE\. É o frete cobrado na nota da carga/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: /^R\$\s1\.250,50$/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(corpos.salvar).toMatchObject({ valor_frete: 1250.5 });
});

const doCadastro = { caminhos: [], listar_entidades: [], meu_aparelho: {}, meu_certificado: { emitente: null, certificado: null, certificadora: null } };

it('sem o cadastro, a DANFE escolhida leva ao que falta; voltar sem fazer não abre o formulário', async () => {
  delete corpos.salvar;
  delete corpos.ler_arquivo;
  servidor({
    ...doCadastro, ler_arquivo: lida, posso_emitir: { pode: false, falta: ['rntrc', 'caminhao'], caminho: null, da_empresa: false },
    meu_cadastro: { caminhoneiro: null, veiculos: [], cnta_ativa: false },
  });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar o arquivo da nota (XML ou PDF)' }));

  expect(await screen.findByText(/^Falta isto do seu cadastro/)).toBeTruthy();
  expect(screen).toHavePathname('/documentos');
  await fireEvent.press(screen.getByRole('link', { name: 'Nota' }));
  expect(await screen.findByRole('button', { name: 'Enviar o arquivo da nota (XML ou PDF)' })).toBeTruthy();
  expect(screen.queryByLabelText('Produto')).toBeNull();
  expect([corpos.ler_arquivo, corpos.salvar]).toEqual([undefined, undefined]);
});

it('só sem o caminhão, a DANFE é lida, a tela pede o caminhão e a volta segue para o que falta na Nota', async () => {
  delete corpos.salvar;
  servidor({
    ...doCadastro, ler_arquivo: lida, posso_emitir: { pode: false, falta: ['caminhao'], caminho: 'Certificado próprio', da_empresa: false },
    meu_cadastro: { caminhoneiro: { nome: 'ZE', caminho: 'Certificado próprio', rntrc: '12345678' }, veiculos: [], cnta_ativa: false },
    salvar: { ...guardada, pendencias: ['o valor do frete'], campos_com_erro: [{ campo: 'valor_frete', texto: 'o valor do frete' }] },
  });
  await lerDanfe();

  expect(await screen.findByRole('heading', { name: 'Caminhão' })).toBeTruthy();
  expect(corpos.salvar).toBeUndefined();
  await fireEvent.press(screen.getByRole('link', { name: 'Nota' }));
  expect(await screen.findByRole('heading', { name: 'Falta só isto' })).toBeTruthy();
  expect(corpos.salvar).toMatchObject({ produto: 'ARROZ TIPO 2 SACO 50KG', nfes: [{ chave: CHAVE }] });
});

// O formulário inteiro só abre em Ver tudo, no lápis ou em Preencher à mão: cada caminho cai na pergunta certa.
it.each([
  ['várias entregas', { campo: 'entregas', texto: 'as entregas' }, 'button', 'Pôr outra entrega'],
  ['só um trecho', { campo: 'trecho', texto: 'de quem você pega a carga' }, 'radio', 'Só um trecho'],
  ['frota da Empresa', { campo: 'veiculo', texto: 'o caminhão' }, 'radio', /ABC1D23|ABC-1D23/],
])('depois da DANFE, %s se resolve no Falta só isto', async (_caminho, falta, papel, nome) => {
  servidor({
    ler_arquivo: lida,
    salvar: { ...guardada, pendencias: [falta.texto], campos_com_erro: [falta] },
    ...(falta.campo === 'veiculo' ? {
      minha: { empresa: { name: 'EMP-1' }, papel: 'Operador', veiculos: [{ name: 'V1', placa: 'ABC1D23', rotulo: 'ABC1D23', tipo: 'Tração' }], motoristas: [], equipe: [] }, mdfe_abertos: [],
    } : {}),
  });
  await lerDanfe();
  expect(await screen.findByRole('heading', { name: 'Falta só isto' })).toBeTruthy();
  expect(screen.queryByLabelText('Produto')).toBeNull();
  expect(screen.getByRole(papel as 'button', { name: nome })).toBeTruthy();
});

it('a carga sem NF-e também cai no Falta só isto, e a recusa do servidor não abre o formulário', async () => {
  servidor({ salvar: { ...guardada, nfes: [], pendencias: ['o valor do frete'], campos_com_erro: [{ campo: 'valor_frete', texto: 'o valor do frete' }] } });
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(screen.getByRole('button', { name: /A carga não tem NF-e/ }));
  await fireEvent.changeText(screen.getByLabelText('O que você vai levar'), 'MUDANCA');
  await fireEvent.press(screen.getByRole('button', { name: 'Seguir com a Nota' }));
  expect(await screen.findByRole('heading', { name: 'Falta só isto' })).toBeTruthy();
  expect(corpos.salvar.declaracao).toBe('MUDANCA');
  expect(screen.getByLabelText('Valor do frete que você recebe (R$)')).toBeTruthy();
  expect(screen.queryByLabelText('Produto')).toBeNull();
});

it('o rascunho da Empresa reaberto sem caminhão deixa escolher um da frota, sem perder os reboques guardados', async () => {
  delete corpos.salvar;
  const rascunho = { ...guardada, empresa: 'EMP-1', reboques: [{ reboque: 'R1' }], pendencias: ['o caminhão'], campos_com_erro: [{ campo: 'veiculo', texto: 'o caminhão' }] };
  servidor({
    ler: rascunho, salvar: { ...rascunho, pendencias: [], campos_com_erro: [] }, mdfe_abertos: [],
    minha: { empresa: { name: 'EMP-1' }, veiculos: [{ name: 'V1', placa: 'ABC1D23', tipo: 'Tração' }, { name: 'R1', placa: 'DEF4G56', tipo: 'Reboque' }], motoristas: [] },
  });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher o que falta' }));
  expect(screen.queryByRole('button', { name: 'Completar o cadastro' })).toBeNull();
  await fireEvent.press(await screen.findByRole('radio', { name: /ABC1D23|ABC-1D23/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(corpos.salvar).toMatchObject({ nota: 'NOTA-1', veiculo: 'V1', reboques: [{ reboque: 'R1' }] });
});

it('na conferência da Empresa, o caminhão e o motorista ficam à vista, e o lápis troca quem dirige', async () => {
  delete corpos.salvar;
  const pronta = { ...guardada, empresa: 'EMP-1', veiculo: 'V1', placa: 'ABC1D23', motorista: 'M1', condutor_nome: 'JOAO DA FROTA', reboques: [], pendencias: [], campos_com_erro: [] };
  servidor({
    ler: pronta, salvar: pronta, mdfe_abertos: [],
    minha: { empresa: { name: 'EMP-1' }, veiculos: [{ name: 'V1', placa: 'ABC1D23', tipo: 'Tração' }], motoristas: [{ name: 'M1', nome: 'JOAO DA FROTA' }, { name: 'M2', nome: 'ANA DA FROTA' }] },
  });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  expect(await screen.findByText('Joao da Frota')).toBeTruthy();
  expect(screen.getByText('ABC1D23')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Corrigir Motorista' }));
  expect(await screen.findByRole('radio', { name: /Joao da Frota|JOAO DA FROTA/ })).toBeChecked();
  await fireEvent.press(screen.getByRole('radio', { name: /Ana da Frota|ANA DA FROTA/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(corpos.salvar).toMatchObject({ nota: 'NOTA-1', motorista: 'M2' });
});

it('com 30 motoristas, a Nota mostra primeiro quem foi nas últimas viagens e acha os outros pelo nome ou CPF', async () => {
  const motoristas = Array.from({ length: 30 }, (_, i) => ({ name: `M${i}`, nome: `MOTORISTA ${i} FICTICIO`, cpf: `000000001${String(i).padStart(2, '0')}` }));
  const aberta = { ...guardada, empresa: 'EMP-1', veiculo: 'V1', placa: 'ABC1D23', motorista: 'M3', condutor_nome: 'MOTORISTA 3 FICTICIO', reboques: [], pendencias: [], campos_com_erro: [] };
  servidor({
    ler: aberta, salvar: aberta, mdfe_abertos: [], recentes: [{ creation: '2026-12-30 10:00:00', veiculo: 'V1', motorista: 'M25', participantes: [], entregas: 0, eixos: 0 }],
    minha: { empresa: { name: 'EMP-1' }, veiculos: [{ name: 'V1', placa: 'ABC1D23', tipo: 'Tração' }], motoristas },
  });
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Corrigir Motorista' }));
  const lista = () => screen.getAllByRole('radio', { name: /^motorista /i }).map((r) => r.props.accessibilityLabel ?? r.props['aria-label']);
  await waitFor(() => expect(lista()[0]).toMatch(/motorista 25 /i));
  expect(lista()).toHaveLength(8);
  await fireEvent.changeText(screen.getByLabelText('Procurar motorista'), '000.000.001-17');
  expect(lista()).toEqual([expect.stringMatching(/motorista 17 /i)]);
  expect(screen.queryByLabelText('Procurar pela placa')).toBeNull(); // um caminhão só
});

it('com o cadastro guiado parado, completar e salvar volta para a mesma Nota, com a DANFE', async () => {
  Object.assign(globalThis, { localStorage: { getItem: (k: string) => (k === 'cadastro-aberto' ? 'CAM-1' : null), setItem: () => undefined, removeItem: () => undefined } });
  const certificado = { situacao: 'Ativo', tipo: 'A1', validade: '2027-12-23', dias_para_vencer: 365, renovar: false };
  const meu = { emitente: { cnpj: '11222333000181', razao_social: 'ZE DA ESTRADA TRANSPORTES', regime: '4', logradouro: 'Rua 1' }, certificado, certificadora: null };
  servidor({
    ...doCadastro, ler_arquivo: lida, posso_emitir: { pode: false, falta: ['emitente'], caminho: 'Certificado próprio', da_empresa: false },
    meu_certificado: meu, salvar_emitente: meu, salvar_caminhoneiro: {},
    meu_cadastro: { caminhoneiro: { name: 'CAM-1', nome: 'ZE', celular: '61988887777', caminho: 'Certificado próprio', rntrc: '12345678' }, veiculos: [{ name: 'V1', tipo: 'Tração', placa: 'ABC1D23', tp_rod: '01' }], cnta_ativa: false },
    salvar: { ...guardada, pendencias: ['o endereço do emitente'], campos_com_erro: [{ campo: 'cadastro', texto: 'o endereço do emitente' }] },
  });
  try {
    await lerDanfe();
    await fireEvent.press(await screen.findByRole('button', { name: 'Completar o cadastro' }));
    await fireEvent.press(await screen.findByRole('button', { name: 'Salvar e continuar' }));

    expect(await screen.findByRole('button', { name: 'Completar o cadastro' })).toBeTruthy();
    expect(screen).toHavePathname('/nota');
    expect(corpos.salvar).toMatchObject({ nota: 'NOTA-1', produto: 'ARROZ TIPO 2 SACO 50KG', nfes: [{ chave: CHAVE }] });
  } finally {
    Reflect.deleteProperty(globalThis, 'localStorage');
  }
});

it('na Nota a seguradora se escolhe pelo nome, e o CNPJ vai junto', async () => {
  esquecerSeguradoras();
  const falta = ['seguradora', 'seguradora_cnpj', 'apolice'].map((campo) => ({ campo, texto: 'o seguro' }));
  servidor({ ler_arquivo: lida, salvar: { ...guardada, pendencias: ['o seguro'], campos_com_erro: falta }, seguradoras: [{ cnpj: '61550141000172', nome: 'Yelum', razao_social: 'YELUM SEGUROS S.A', nomes_antigos: 'Liberty Seguros' }] });
  await lerDanfe();
  await fireEvent.changeText(await screen.findByLabelText('Seguradora'), 'Liberty');
  await fireEvent.press(await screen.findByRole('button', { name: 'Yelum YELUM SEGUROS S.A' }));
  await screen.findByRole('button', { name: /^Seguradora: YELUM SEGUROS S.A, CNPJ/ });
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir' }));
  expect(corpos.salvar).toMatchObject({ seguradora: 'YELUM SEGUROS S.A', seguradora_cnpj: '61550141000172' });
});
