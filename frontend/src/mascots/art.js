const catPalette = {
  '.': null, k: '#30233b', a: '#9079ab', b: '#c6afd4',
  w: '#fff4e6', p: '#e9a0ae', r: '#cc5769', g: '#ffd985',
}

const catHead = [
  '..k..........k..',
  '..kk........kk..',
  '..kpk......kpk..',
  '..kaakkkkkkaak..',
  '..kbaaaaaaaabk..',
  '.kabaaaaaaaaak..',
]

const catFace = [
  '.kakgkakgkaaak..',
  '.kaakaakaapaak..',
  '.kpaawpwwapaak..',
  '..kaaawwaaaak...',
]

const catBody = [
  '...krrrrrrkk.k..',
  '...kbawwaaak.b..',
  '...kaawwaaaakk..',
  '...kaaaaaaakk...',
]

function catFrame(face, legs) {
  return ['', ...catHead, ...face, ...catBody, ...legs, ''].map((row) => row.padEnd(16, '.'))
}

const catStand = catFrame(catFace, ['...kkk..kkk.....', '...kwk..kwk.....'])
const catLookUp = catFrame([
  '.kakgkakgkaaak..',
  '.kakgkakgkpaak..',
  '.kaaawpwwaaaak..',
  '..kaawkwaaaak...',
], ['....kk..kk......', '....wk..kw......'])

export const momoSkin = {
  name: 'Momo',
  palette: catPalette,
  size: { w: 16, h: 18 },
  anchor: { x: 8, y: 17 },
  frames: {
    idle: catStand,
    held: catLookUp,
    fall: catLookUp,
    walk: [
      catFrame(catFace, ['..kkk....kk.....', '..kwk.....wk....']),
      catFrame(catFace, ['....kk..kkk.....', '.....wk.kwk.....']),
    ],
  },
}

const dogPalette = {
  k: '#422c24', a: '#db8b41', h: '#ffc27b', w: '#fff4dc',
  p: '#d58285', r: '#4a8063',
}

const dogHead = [
  '....kk....kk........',
  '...khak..kahk.......',
  '...khpk..kphk.......',
  '...khakkkkahk.......',
  '..khaaaaaaahk.......',
  '.khaakaaakaakk...kk.',
  '.khawaaawaaaak..kwk.',
  '.kwhwkwawhhaak..kahk',
  '.kwwwwpwwaaakk.khak.',
  '..kwwwwwaakaaakkak..',
]
const dogBody = [
  '...kkrrkkkhhhaaak...',
  '...kwwaahaaaaahak...',
  '...kwaaaaaaaaahk....',
  '....kkwwwwaaakk.....',
]

const dogStand = [...dogHead, ...dogBody, '....kwk..kwk........', '....kkk..kkk........']
const dogWalk = [
  [...dogHead, ...dogBody, '...kwk....kwk.......', '...kk.....kk........'],
  [...dogHead, ...dogBody, '.....kwkkwk.........', '.....kk.kk..........'],
]
const dogSit = [...dogHead, ...dogBody, '...kwwkakwkk........', '...kkkkkwwkk........']

const dogGridSize = 20

function dogImage(rows, pixels, turn = 0) {
  const canvas = document.createElement('canvas')
  const size = dogGridSize * pixels
  canvas.width = canvas.height = size
  const ctx = canvas.getContext('2d')
  ctx.translate(size / 2, size / 2)
  ctx.rotate(turn)
  ctx.translate(-size / 2, -size / 2)
  rows.forEach((row, y) => {
    Array.from(row).forEach((pixel, x) => {
      if (!dogPalette[pixel]) return
      ctx.fillStyle = dogPalette[pixel]
      ctx.fillRect(x * pixels, (y + 3) * pixels, pixels, pixels)
    })
  })
  return canvas.toDataURL()
}

export function soraConfig({ pixels, cssPixels }) {
  const still = dogImage(dogStand, pixels)
  const sit = dogImage(dogSit, pixels)
  const walk = dogWalk.map((frame) => dogImage(frame, pixels))
  const side = dogWalk.map((frame) => dogImage(frame, pixels, Math.PI / 2))
  return {
    size: dogGridSize * cssPixels,
    ALLOWANCES: ['bottom', 'left', 'right'],
    ORIGINAL_ACTIONS: ['walk', 'walk', 'walk', 'sit'],
    EDGE_ACTIONS: ['climb', 'climb', 'fall'],
    JUMP_CHANCE: 0.65,
    walkspeed: 51,
    jumpspeed: 185,
    fallspeed: 230,
    gettingupspeed: 280,
    walk: { frames: walk, interval: 185, loops: 6 },
    sit: { frames: [sit], interval: 650 },
    forcewalk: { loops: 5 },
    jump: { frames: [still, ...walk], interval: 150 },
    falling: { frames: [still], interval: 210 },
    fallen: { frames: [sit], interval: 170 },
    hangstillSide: { frames: [side[0]], interval: 490 },
    climbSide: { frames: side, interval: 190, loops: 5 },
  }
}
