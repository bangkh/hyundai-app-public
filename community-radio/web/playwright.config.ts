import {defineConfig} from '@playwright/test';
export default defineConfig({testDir:'./e2e',webServer:{command:'python -m uvicorn app.main:app --host 127.0.0.1 --port 8000',cwd:'../backend',url:'http://127.0.0.1:8000/api/health',env:{RADIO_DB:'e2e.sqlite3'},reuseExistingServer:false},workers:1,use:{baseURL:'http://127.0.0.1:8000',viewport:{width:1440,height:1100}},reporter:'list'});
