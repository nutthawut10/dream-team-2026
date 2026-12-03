from typing import Union
from fastapi import FastAPI
from server import *
import pymysql
import uvicorn


def server():
    global con
    con = pymysql.connect(host = HOST,
                        user = USER,
                        password = PASS,
                        database = DATABASE,
                        charset='utf8mb4',
                        cursorclass=pymysql.cursors.DictCursor)
    


server()
cur = con.cursor()
sql = "SELECT * FROM tb_workout_inputdata ORDER BY wo_date DESC"
cur.execute(sql)
datas = cur.fetchall()   


all_activity = []
for row in datas:
    #all_activity.append()
    print(row['id'])