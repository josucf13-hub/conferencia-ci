import { Linking, Pressable, StyleSheet, Text, View, type TextStyle } from 'react-native';
import { cor, letra, raio } from './tema';
import * as br from './formatos';

// Formato de rota.emissor.nfse.passo_a_passo (rota/emissor/test_paa.py).
export type PassoAPasso = { cnpj: string; de_novo: boolean; pela_cnta?: boolean }; // sem a CNTA, a procuradora é a empresa do app

// Perguntas frequentes da NFS-e v1.5 (23/11/2026), assunto 28.2: a procuração sai no Portal de Serviços da
// Receita Federal, em "Nova Autorização", com o serviço específico da NFS-e.
const PORTAL = 'https://servicos.receitafederal.gov.br';

// Cada passo leva uma imagem desenhada da tela, com o que tocar em destaque.
// shortcut: desenhos da tela, não fotos do portal; trocar por capturas reais tiradas no piloto da Fase 2.
const PASSOS = (cnpj: string, quem: string) => [
  { texto: 'Abra o Portal de Serviços da Receita Federal e entre na sua conta.', tela: 'Portal de Serviços', destaque: 'Entrar' },
  { texto: `Toque em "Nova Autorização" e informe o CNPJ ${quem} como procuradora: ${cnpj}.`, tela: 'Nova Autorização', destaque: `CNPJ ${cnpj}` },
  { texto: 'Escolha até quando a procuração vale. Quanto mais tempo, menos vezes você repete isto.', tela: 'Vigência', destaque: 'Válida até' },
  { texto: 'Na lista de serviços, marque o serviço da NFS-e.', tela: 'Serviços', destaque: '☑ NFS-e' },
  { texto: 'Confira, confirme e assine. Depois volte aqui e emita a nota.', tela: 'Confirmar', destaque: 'Assinar' },
];

export function ProcuracaoNFSe(props: { dados: PassoAPasso; texto: TextStyle; secao: TextStyle; cor: string }) {
  const { dados, texto, secao, cor } = props;
  const [a, da, com] = dados.pela_cnta ? ['à CNTA', 'da CNTA', 'com a CNTA como sua procuradora'] : ['à empresa do app', 'da empresa do app', 'com a empresa do app como sua procuradora'];
  return (
    <View style={estilos.bloco}>
      <Text style={secao}>{`Procuração ${a}`}</Text>
      <Text style={texto}>
        {dados.de_novo
          ? `A procuração ${a} não está valendo e a NFS-e foi recusada (E0718). Faça de novo os passos abaixo.`
          : `A NFS-e do frete dentro da cidade sai em seu nome, ${com}. Faça isto uma vez:`}
      </Text>
      <Text style={texto}>
        Antes, confirme na prefeitura da sua cidade se o seu CPF está no cadastro da NFS-e nacional (CNC), como autônomo. Sem essa autorização, a nota não sai.
      </Text>
      {PASSOS(br.documento(dados.cnpj), da).map((p, i) => (
        <View key={p.tela} style={estilos.passo}>
          <Text style={texto}>{`${i + 1}. ${p.texto}`}</Text>
          <View accessible role="img" aria-label={`Passo ${i + 1}: tela ${p.tela}`} style={[estilos.tela, { borderColor: cor }]}>
            <View style={[estilos.barra, { backgroundColor: cor }]}>
              <Text style={estilos.textoBarra}>{p.tela}</Text>
            </View>
            <View style={estilos.linha} />
            <View style={estilos.linha} />
            <View style={[estilos.destaque, { borderColor: cor }]}>
              <Text style={[estilos.textoDestaque, { color: cor }]}>{p.destaque}</Text>
            </View>
          </View>
        </View>
      ))}
      <Pressable role="link" aria-label="Abrir o Portal de Serviços da Receita Federal" onPress={() => Linking.openURL(PORTAL)}>
        <Text style={[texto, estilos.link, { color: cor }]}>Abrir o Portal de Serviços da Receita Federal</Text>
      </Pressable>
    </View>
  );
}

const estilos = StyleSheet.create({
  bloco: { width: '100%', marginTop: 8 },
  passo: { marginBottom: 12 },
  tela: { borderWidth: 2, borderRadius: raio.placa, overflow: 'hidden', paddingBottom: 12, maxWidth: 320 },
  barra: { padding: 8 },
  textoBarra: { color: cor.sobreAcao, fontFamily: letra.texto, fontSize: 16, fontWeight: '700' },
  linha: { height: 10, backgroundColor: cor.linha, borderRadius: raio.campo, marginHorizontal: 12, marginTop: 10 },
  destaque: { borderWidth: 3, borderRadius: raio.campo, marginHorizontal: 12, marginTop: 12, padding: 10, alignItems: 'center' },
  textoDestaque: { fontFamily: letra.texto, fontSize: 18, fontWeight: '700', color: cor.tinta },
  link: { textDecorationLine: 'underline' },
});
