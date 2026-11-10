import{test,expect}from'@playwright/test';
test.beforeEach(async({request})=>{await request.delete('/api/profile/history');await request.patch('/api/profile',{data:{interests:['일상','IT'],level:1,axes:{profanity:4,sexual:1,violence:1,dark_humor:2}}})});
test('queue, silent playback, pause, skip, feedback and resume',async({page})=>{
 const errors:string[]=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('/');await expect(page.getByRole('button',{name:'방송 편성하기'})).toBeEnabled();
 await page.getByRole('button',{name:'방송 편성하기'}).click();await expect(page.getByRole('button',{name:'재생',exact:true})).toBeEnabled();
 await page.getByLabel('재생 방식').selectOption('silent');await page.getByRole('button',{name:'재생',exact:true}).click();
 await expect(page.getByText('재생 중',{exact:true})).toBeVisible();await page.waitForTimeout(1200);
 await page.getByRole('button',{name:'일시정지',exact:true}).click();await expect(page.getByText('일시정지',{exact:true})).toBeVisible();
 const first=await page.locator('.player-title h2').innerText();await page.getByRole('button',{name:'다음 사연'}).click();await expect(page.locator('.player-title h2')).not.toHaveText(first);
 await page.getByRole('button',{name:'♡ 좋아요'}).click();await expect(page.getByRole('status')).toContainText('취향을 반영');
 const second=await page.locator('.player-title h2').innerText();await page.reload();await expect(page.locator('.player-title h2')).toHaveText(second);
 await page.screenshot({path:'../docs/desktop-preview.png',fullPage:true});expect(errors).toEqual([]);
});
test('downshift cancels playback, settings persist and high levels locked',async({page})=>{
 await page.goto('/');await page.getByRole('button',{name:'방송 편성하기'}).click();await page.getByLabel('재생 방식').selectOption('silent');await page.getByRole('button',{name:'재생',exact:true}).click();
 await expect(page.getByText('재생 중',{exact:true})).toBeVisible();await page.getByRole('button',{name:'수위 즉시 낮추기 · 패밀리'}).click();await expect(page.getByText('재생 대기',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'취향 설정',exact:true}).click();await expect(page.getByRole('button',{name:/3 · 매운맛/})).toBeDisabled();await expect(page.getByRole('button',{name:/0 · 패밀리/})).toHaveClass('selected');
 await page.reload();await page.getByRole('button',{name:'취향 설정',exact:true}).click();await expect(page.getByRole('button',{name:/0 · 패밀리/})).toHaveClass('selected');
});
test('network failure is visible and does not start playing',async({page})=>{
 await page.goto('/');await page.getByRole('button',{name:'방송 편성하기'}).click();await page.route('**/api/radio/episodes/*/audio',r=>r.abort());await page.getByRole('button',{name:'재생',exact:true}).click();await expect(page.getByRole('alert')).toBeVisible();await expect(page.getByText('재생 대기',{exact:true})).toBeVisible();
});
test('report hides story and history deletion clears session',async({page})=>{
 await page.goto('/');await page.getByRole('button',{name:'방송 편성하기'}).click();const first=await page.locator('.player-title h2').innerText();await page.getByRole('button',{name:'⚑ 신고'}).click();await expect(page.locator('.queue-list')).not.toContainText(first);
 await page.getByRole('button',{name:'취향 설정',exact:true}).click();await page.getByRole('button',{name:'청취 이력 삭제',exact:true}).click();await expect(page.getByRole('status')).toContainText('삭제했습니다');await page.getByRole('button',{name:'라디오',exact:true}).click();await expect(page.getByRole('button',{name:'재생',exact:true})).toBeDisabled();
});
test('mobile layout has no horizontal overflow',async({page})=>{
 await page.setViewportSize({width:390,height:844});await page.goto('/');await expect(page.getByRole('button',{name:'방송 편성하기'})).toBeEnabled();expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy();await page.screenshot({path:'../docs/mobile-preview.png',fullPage:true});
});
test('all uploaded stories, selected playback, warning filter and profanity preview',async({page})=>{
 await page.goto('/');await page.getByRole('button',{name:'사연 보관함',exact:true}).click();
 await expect(page.getByRole('button',{name:'이 사연 듣기'})).toHaveCount(33);
 await page.getByLabel('제목 검색').fill('15만 원');
 await page.getByRole('button',{name:'이 사연 듣기'}).click();
 await expect(page.locator('.player-title h2')).toHaveText('15만 원짜리 점심 뒤에 받은 20만 원');
 await page.getByRole('button',{name:'취향 설정',exact:true}).click();
 await page.getByLabel('위험한 운전',{exact:true}).check();
 await page.getByLabel('검사할 텍스트').fill('씨.발 오늘 늦었다');
 await page.getByRole('button',{name:'필터 검사',exact:true}).click();
 await expect(page.getByText('[순화] 오늘 늦었다',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'사연 보관함',exact:true}).click();
 await page.getByLabel('제목 검색').fill('면허');
 await expect(page.getByRole('button',{name:'이 사연 듣기'})).toBeDisabled();
 await page.screenshot({path:'test-results/catalog.png',fullPage:true});
});
