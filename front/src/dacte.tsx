// "Mostrar na fiscalização": o Motorista abre o DACTE dentro do app. O dono do caminhão lê quem abriu e quando.
import { useState } from 'react';
import { Image, Modal, ScrollView, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Botao, useAcao } from './componentes';
import { paginasDoDacte } from './dacte-guardado';
import { quando } from './frete';
import { Aviso, botoes, e, Placa } from './pecas';
import { subir } from './rascunho';
import { guardarAbertura, type Viagem } from './viagem';

export function MostrarNaFiscalizacao({ v }: { v: Viagem }) {
  const [avisado, setAvisado] = useState(false);
  const [paginas, setPaginas] = useState<string[]>();
  const { erro, ocupado, agir } = useAcao();
  const abrir = () => agir(async () => {
    const lidas = await paginasDoDacte(v);
    await guardarAbertura(v); // antes de mostrar: sem o registro no aparelho, não abre
    setPaginas(lidas);
    setAvisado(false);
    void subir().catch(() => {});
  });
  return (
    <>
      {!avisado && <Botao secundario e={botoes} texto="Mostrar na fiscalização" acao={() => setAvisado(true)} />}
      {avisado && (
        <View role="group" aria-label="Mostrar na fiscalização" style={{ gap: 12 }}>
          <Text style={e.forte}>O DACTE mostra o valor do frete. Abra só para a fiscalização.</Text>
          <Text style={e.apoio}>Cada abertura fica registrada, com o seu nome, o dia e a hora, e aparece para o dono do caminhão.</Text>
          <Text style={e.apoio}>O app não tem botão para enviar nem salvar este arquivo, mas não consegue impedir foto ou captura da tela.</Text>
          <Botao e={botoes} texto="Abrir e registrar" ocupado={ocupado} acao={abrir} />
          <Botao secundario e={botoes} texto="Voltar" ocupado={ocupado} acao={() => setAvisado(false)} />
        </View>
      )}
      <Aviso texto={erro} />
      {!!paginas && <Paginas paginas={paginas} fechar={() => setPaginas(undefined)} />}
    </>
  );
}

function Paginas({ paginas, fechar }: { paginas: string[]; fechar: () => void }) {
  const [ampliado, setAmpliado] = useState(false);
  const bordas = useSafeAreaInsets();
  const largura = useWindowDimensions().width * (ampliado ? 2.5 : 1);
  return (
    <Modal visible animationType="fade" onRequestClose={fechar}>
      <View style={{ flex: 1, backgroundColor: '#fff', paddingTop: bordas.top, paddingBottom: bordas.bottom }}>
        <ScrollView keyboardShouldPersistTaps="handled">
          <ScrollView horizontal keyboardShouldPersistTaps="handled">
            <View>
              {paginas.map((p, i) => (
                <Image key={i} source={{ uri: `data:image/png;base64,${p}` }} resizeMode="contain" style={{ width: largura, aspectRatio: 210 / 297 }}
                  accessible accessibilityLabel={`DACTE, página ${i + 1} de ${paginas.length}`} />
              ))}
            </View>
          </ScrollView>
        </ScrollView>
        <View style={e.rodape}>
          <Botao secundario e={botoes} texto={ampliado ? 'Ver a página inteira' : 'Ampliar'} acao={() => setAmpliado(!ampliado)} />
          <Botao e={botoes} texto="Fechar o DACTE" acao={fechar} />
        </View>
      </View>
    </Modal>
  );
}

/** Na Viagem do dono do caminhão, sem aviso: a lista só existe se alguém abriu. */
export const AberturasDoDacte = ({ v }: { v: Viagem }) =>
  v.aberturas?.length ? (
    <View role="group" aria-label="Aberturas do DACTE"><Placa>
      <Text style={e.forte}>O motorista abriu o DACTE, que mostra o valor do frete:</Text>
      {v.aberturas.map((a) => (
        <Text key={a.name} style={e.apoio}>
          {`${a.nome}, em ${quando(a.hora)}${a.offline ? ', sem sinal' : ''}${a.relogio_alterado ? '. O relógio do aparelho não foi conferido' : ''}.`}
        </Text>
      ))}
    </Placa></View>
  ) : null;
