import { fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';

import { chave } from '../src/formatos';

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
  sugestao: { subcontratacao: false, toma: '3', motivo: 'Modalidade do frete 1 na DANFE: quem paga é o destinatário.' },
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
  expect(await screen.findByText(/já está na Nota NOTA-9\. Modalidade do frete 1.*Confira os campos/)).toBeTruthy();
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

it('a apólice digitada uma vez se guarda no cadastro com um toque', async () => {
  const falta = ['seguradora', 'seguradora_cnpj', 'apolice'].map((campo) => ({ campo, texto: 'o seguro' }));
  servidor({ ler_arquivo: lida, salvar: { ...guardada, pendencias: ['o seguro'], campos_com_erro: falta }, salvar_apolice: {} });
  await lerDanfe();
  const guardar = () => screen.queryByRole('button', { name: 'Guardar esta apólice para as próximas Notas' });

  await fireEvent.changeText(await screen.findByLabelText('CNPJ da seguradora'), '55666777000181');
  await fireEvent.changeText(screen.getByLabelText('Seguradora'), 'SEGURADORA FICTICIA');
  expect(guardar()).toBeNull();
  await fireEvent.changeText(screen.getByLabelText('Número da apólice'), 'APOL-1');
  await fireEvent.press(guardar()!);

  expect(corpos.salvar_apolice).toEqual({ seguradora: 'SEGURADORA FICTICIA', seguradora_cnpj: '55666777000181', apolice: 'APOL-1' });
  expect(await screen.findByText(/Na próxima Nota ela já vem preenchida/)).toBeTruthy();
  expect(guardar()).toBeNull();
});
