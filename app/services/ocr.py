import cv2
import easyocr
import pymysql
from server import get_db_connection, close_db_connection, HOST, USER, PASS, DATABASE
import time

# Local server() function removed. Using server.get_db_connection() directly.
    
def core_ocr():
    # read image 
    image = cv2.imread(r'D:/Dream Team/' + str(path_img))
    # # show the image, provide window name first
    cv2.imshow('image window', image)
    cv2.waitKey(0)

    image_gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    image_wb = cv2.threshold(image_gray, 195, 255, cv2.THRESH_BINARY)[1]


    reader = easyocr.Reader(['en'],gpu=True)
    result = reader.readtext(image_wb,detail=0)

    print(result)



if __name__ == '__main__':

    con = None
    try:
        con = get_db_connection()
        if not con:
            print("Cannot connect to database")
            exit()
            
        cur = con.cursor()
        sql = "SELECT * FROM tb_workout_inputdata WHERE wo_checking = 1 ORDER BY wo_date DESC"
        cur.execute(sql)
        healthinput_datas = cur.fetchall()

        path_img = healthinput_datas[0]['wo_pic']
        print(path_img)
    except Exception as e:
        print(f"Error: {e}")
    finally:
        if con:
            close_db_connection(con)


    core_ocr()






    # # show the image, provide window name first
    # #cv2.imshow('image window', image)
    # cv2.imshow('image window', image_wb)
    # # add wait key. window waits until user presses a key
    # cv2.waitKey(0)
    # # and finally destroy/close all open windows
    # cv2.destroyAllWindows()