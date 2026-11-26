import Shell from './app/Shell'
import { useRoute } from './app/route'
import { HomeView } from './home/HomeView'

export default function App() {
  return useRoute().view === 'home' ? <HomeView /> : <Shell />
}
